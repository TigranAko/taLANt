(() => {
  'use strict';

  function basePath() {
    const path = window.location.pathname;
    return path.endsWith('/') ? path : path.slice(0, path.lastIndexOf('/') + 1);
  }

  function requestedTable() {
    try {
      const params = new URLSearchParams(window.location.search);
      const raw = params.get('code') || params.get('table') || '';
      return raw.trim().toUpperCase();
    } catch (_) {
      return '';
    }
  }

  function syncTableUrl(code) {
    try {
      const url = new URL(window.location.href);
      if (code) {
        url.searchParams.set('code', code);
        url.searchParams.delete('table');
      } else {
        url.searchParams.delete('code');
        url.searchParams.delete('table');
      }
      window.history.replaceState(null, '', url);
    } catch (_) { /* адресная строка может быть недоступна */ }
  }

  const LETTERS = 'АБВГДЕЖЗИК';
  const TOKEN_KEY = 'seabattle.lan.token.v1';
  const NAME_KEY = 'seabattle.lan.name.v1';
  const SOUND_KEY = 'seabattle.lan.sound.v1';
  const SIZE_COUNTS = { 4: 1, 3: 2, 2: 3, 1: 4 };
  const FLEET_SPEC = [4, 3, 3, 2, 2, 2, 1, 1, 1, 1];
  const FALLBACK_FLEET = [
    [0, 1, 2, 3], [20, 21, 22], [40, 41, 42],
    [60, 61], [63, 64], [66, 67],
    [80], [82], [84], [86],
  ];

  const NEIGHBORS = Array.from({ length: 100 }, (_, cell) => {
    const row = Math.floor(cell / 10);
    const col = cell % 10;
    const out = [];
    for (let dr = -1; dr <= 1; dr += 1) {
      for (let dc = -1; dc <= 1; dc += 1) {
        if (dr === 0 && dc === 0) continue;
        const nr = row + dr;
        const nc = col + dc;
        if (nr >= 0 && nr < 10 && nc >= 0 && nc < 10) out.push(nr * 10 + nc);
      }
    }
    return out;
  });

  const CANDIDATES = {};
  for (let size = 1; size <= 4; size += 1) {
    const list = [];
    for (let anchor = 0; anchor < 100; anchor += 1) {
      const horizontal = shipCellsRaw(anchor, size, 'h');
      const vertical = shipCellsRaw(anchor, size, 'v');
      if (horizontal.inBounds) list.push(horizontal.cells);
      if (size > 1 && vertical.inBounds) list.push(vertical.cells);
    }
    CANDIDATES[size] = list;
  }

  const ICONS = {
    crosshair: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="6.5"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/></svg>',
    flag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 21V4M6 5h11l-2.2 4 2.2 4H6"/></svg>',
    trophy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 21h8M12 17v4M7 4h10v4a5 5 0 0 1-10 0V4Z"/><path d="M7 6H4v1a3 3 0 0 0 3 3M17 6h3v1a3 3 0 0 1-3 3"/></svg>',
    lose: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="8.5" opacity=".45"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/><path d="m9.2 9.2 5.6 5.6M14.8 9.2l-5.6 5.6"/></svg>',
    soundOn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4Z" fill="currentColor" fill-opacity=".14"/><path d="M16 8.5a5 5 0 0 1 0 7M18.5 6a8.5 8.5 0 0 1 0 12"/></svg>',
    soundOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4Z" fill="currentColor" fill-opacity=".14"/><path d="m16.2 9.2 5 5.6M21.2 9.2l-5 5.6"/></svg>',
  };

  const el = {};
  const app = {
    token: null,
    state: null,
    round: null,
    busy: false,
    entryBusy: false,
    localFleet: [],
    selectedSize: 4,
    orientation: 'h',
    hoverCell: null,
    placementMsg: { text: '', type: '' },
    battleTab: 'enemy',
    serverUrls: [],
    soundOn: true,
    audio: null,
    pollAbort: null,
    pollToken: null,
    modalOpen: false,
    lastSoundKey: null,
    currentScreen: null,
    toastTimer: null,
    rooms: [],
    roomsSignature: '',
    roomsTimer: null,
    roomsPollSeq: 0,
    roomsError: false,
  };

  const storage = {
    get(store, key) {
      if (store === localStorage && window.GamesAccount) return window.GamesAccount.storageGet(key);
      try { return store.getItem(key); } catch (_) { return null; }
    },
    set(store, key, value) {
      if (store === localStorage && window.GamesAccount) {
        window.GamesAccount.storageSet(key, value);
        return;
      }
      try { store.setItem(key, value); } catch (_) { /* хранилище может быть недоступно */ }
    },
    remove(store, key) {
      if (store === localStorage && window.GamesAccount) {
        window.GamesAccount.storageRemove(key);
        return;
      }
      try { store.removeItem(key); } catch (_) { /* хранилище может быть недоступно */ }
    },
  };

  function withAuthToken(body) {
    const account = window.GamesAccount;
    if (account && account.isLoggedIn()) {
      return Object.assign({}, body, { authToken: account.getAuthToken() });
    }
    return body;
  }

  function accountName() {
    const account = window.GamesAccount;
    if (account && account.isLoggedIn()) return account.getUsername().slice(0, 20);
    return '';
  }

  // ---------- Сетевые запросы ----------

  async function api(path, options = {}) {
    const { method = 'GET', body = null, token = null, signal = null } = options;
    const headers = {};
    if (body !== null) headers['Content-Type'] = 'application/json';
    if (token) headers['X-Player-Token'] = token;

    let response;
    try {
      response = await fetch(basePath() + 'api/' + path, {
        method,
        headers,
        cache: 'no-store',
        signal,
        body: body !== null ? JSON.stringify(body) : null,
      });
    } catch (err) {
      if (err && err.name === 'AbortError') throw err;
      const networkError = new Error('Нет связи с сервером');
      networkError.network = true;
      throw networkError;
    }

    let data = null;
    try { data = await response.json(); } catch (_) { data = null; }
    if (!response.ok) {
      const requestError = new Error((data && data.error) || 'Ошибка сервера');
      requestError.status = response.status;
      throw requestError;
    }
    return data || {};
  }

  async function postAction(path, body) {
    if (app.busy || !app.token) return null;
    const token = app.token;
    app.busy = true;
    try {
      const result = await api(path, { method: 'POST', body: body || {}, token });
      if (app.token !== token) return null;
      setConnection(true);
      if (result.state) setState(result.state);
      return result;
    } catch (err) {
      if (app.token !== token) return null;
      if (err.status === 401) {
        handleSessionLost('Сессия завершена. Войдите снова.');
        return null;
      }
      if (err.network) setConnection(false);
      showToast(err.message || 'Не удалось выполнить действие', 'error');
      return null;
    } finally {
      if (app.token === token) app.busy = false;
    }
  }

  function startPolling(token) {
    if (!token) return;
    stopPolling();
    const controller = new AbortController();
    app.pollAbort = controller;
    app.pollToken = token;

    (async () => {
      while (app.token === token && !controller.signal.aborted) {
        const since = app.state ? app.state.version : -1;
        try {
          const result = await api(`state?since=${since}`, {
            token,
            signal: controller.signal,
          });
          if (app.token !== token || controller.signal.aborted) return;
          setConnection(true);
          if (result.state) setState(result.state);
        } catch (err) {
          if (err && err.name === 'AbortError') return;
          if (controller.signal.aborted || app.token !== token) return;
          if (err.status === 401) {
            handleSessionLost('Соперник начал игру с другим игроком. Войдите снова, чтобы занять свободное место.');
            return;
          }
          setConnection(false);
          await sleep(1000);
        }
      }
    })();
  }

  function stopPolling() {
    if (app.pollAbort) {
      try { app.pollAbort.abort(); } catch (_) { /* уже остановлен */ }
    }
    app.pollAbort = null;
    app.pollToken = null;
  }

  function sleep(ms) {
    return new Promise((resolve) => { window.setTimeout(resolve, ms); });
  }

  function setConnection(ok) {
    el.netStatus.classList.toggle('is-offline', !ok);
    el.netText.textContent = ok ? 'В сети' : 'Переподключение…';
  }

  function updateTopbarRoom(state) {
    if (!el.topbarRoom || !el.topbarRoomCode) return;
    const code = state && state.table ? String(state.table) : '';
    el.topbarRoom.hidden = !code;
    if (!code) {
      el.topbarRoomCode.textContent = '';
      el.topbarRoom.title = 'Ваша комната';
      return;
    }
    const roomName = state.room_name || `Комната ${code}`;
    el.topbarRoomCode.textContent = code;
    el.topbarRoom.title = `${roomName} · код ${code}`;
  }

  // ---------- Состояние и экраны ----------

  function resetPlacement() {
    app.localFleet = [];
    app.selectedSize = 4;
    app.orientation = 'h';
    app.hoverCell = null;
    app.placementMsg = { text: '', type: '' };
    app.battleTab = 'enemy';
    app.lastSoundKey = null;
  }

  function setState(state, options = {}) {
    if (!state || typeof state.version !== 'number') return;
    if (app.state && state.version < app.state.version) return;

    const prev = app.state;
    const silentInit = Boolean(options.initial || !prev);
    const roundChanged = state.round !== app.round && !(prev && prev.round === state.round);
    if (roundChanged) {
      app.round = state.round;
      resetPlacement();
    }

    app.state = state;
    detectSounds(prev, state, silentInit || roundChanged);
    render();
  }

  function render() {
    const state = app.state;
    if (!state) {
      showEntry();
      return;
    }
    el.topbar.hidden = false;
    updateTopbarRoom(state);

    if (state.phase === 'waiting') {
      hideResultModal();
      renderWaiting(state);
      setScreen('waiting');
    } else if (state.phase === 'placement') {
      hideResultModal();
      renderPlacement(state);
      setScreen('placement');
    } else if (state.phase === 'battle') {
      renderBattle(state);
      setScreen('battle');
      hideResultModal();
    } else if (state.phase === 'finished') {
      renderBattle(state);
      setScreen('battle');
      showResultModal(state);
    } else {
      showEntry();
    }
  }

  function setScreen(name) {
    if (app.currentScreen === name) return;
    app.currentScreen = name;
    document.body.dataset.screen = name;
    for (const key of Object.keys(el.screens)) {
      el.screens[key].hidden = key !== name;
    }
    window.scrollTo(0, 0);
  }

  function showEntry(message, type) {
    hideResultModal();
    el.topbar.hidden = true;
    updateTopbarRoom(null);
    app.currentScreen = null;
    setScreen('entry');
    setEntryBusy(false);
    if (message) showEntryMessage(message, type || 'error');
    else hideEntryMessage();
    startRoomsPolling();
  }

  function setEntryBusy(busy, text) {
    app.entryBusy = busy;
    el.nameInput.disabled = busy;
    if (el.roomNameInput) el.roomNameInput.disabled = busy;
    if (el.codeInput) el.codeInput.disabled = busy;
    el.btnJoin.disabled = busy;
    if (el.btnCreate) el.btnCreate.disabled = busy;
    if (el.btnJoinCode) el.btnJoinCode.disabled = busy;
    if (el.btnRefreshRooms) el.btnRefreshRooms.disabled = busy;
    el.btnJoinText.textContent = busy
      ? (text || 'Подождите…')
      : 'Быстрый подбор без кода';
    if (el.btnCreateText) {
      el.btnCreateText.textContent = busy ? 'Подождите…' : 'Создать комнату';
    }
    if (el.roomsList) el.roomsList.classList.toggle('is-busy', busy);
  }

  function showEntryMessage(text, type) {
    el.entryMessage.hidden = false;
    el.entryMessage.textContent = text;
    el.entryMessage.className = 'form-msg' + (type === 'info' ? ' is-info' : '');
  }

  function hideEntryMessage() {
    el.entryMessage.hidden = true;
    el.entryMessage.textContent = '';
  }

  function showToast(text, type) {
    window.clearTimeout(app.toastTimer);
    el.toast.hidden = false;
    el.toast.textContent = text;
    el.toast.className = 'toast' + (type ? ' is-' + type : '');
    app.toastTimer = window.setTimeout(() => { el.toast.hidden = true; }, 3400);
  }

  function readPlayerName() {
    const fromAccount = accountName();
    if (fromAccount) return fromAccount;
    const name = el.nameInput.value.trim().replace(/\s+/g, ' ');
    if (!name) {
      showEntryMessage('Введите имя игрока.', 'error');
      el.nameInput.focus();
      return null;
    }
    if (name.length > 20) {
      showEntryMessage('Имя должно быть не длиннее 20 символов.', 'error');
      el.nameInput.focus();
      return null;
    }
    return name;
  }

  function showEntryRequestError(err, fallback) {
    setEntryBusy(false);
    if (err && err.network) {
      showEntryMessage('Нет связи с сервером. Проверьте, что он запущен, и попробуйте снова.', 'error');
    } else if (err && err.status === 409) {
      showEntryMessage('Стол уже занят: играют два игрока. Попробуйте войти позже.', 'error');
    } else {
      showEntryMessage((err && err.message) || fallback || 'Не удалось войти в игру.', 'error');
    }
  }

  async function handleJoinSubmit(event) {
    event.preventDefault();
    if (app.entryBusy) return;
    const name = readPlayerName();
    if (!name) return;

    ensureAudio();
    hideEntryMessage();
    setEntryBusy(true, 'Подключаемся…');
    // Если восстановление после обрыва связи не удалось, старый токен
    // всё ещё может принадлежать нашей сессии на сервере.
    const savedToken = storage.get(sessionStorage, TOKEN_KEY);
    try {
      const table = requestedTable();
      let result;
      try {
        result = await api('join', {
          method: 'POST',
          body: withAuthToken(table ? { name, table } : { name }),
          token: savedToken || null,
        });
      } catch (err) {
        // Ссылка на стол могла устареть после перезапуска сервера —
        // в этом случае просто подбираем свободный стол.
        if (err && err.status === 404 && table) {
          result = await api('join', {
            method: 'POST',
            body: withAuthToken({ name }),
            token: savedToken || null,
          });
        } else {
          throw err;
        }
      }
      startSession(result.token, result.state);
    } catch (err) {
      showEntryRequestError(err, 'Не удалось войти в игру.');
    }
  }

  async function handleCreateSubmit(event) {
    event.preventDefault();
    if (app.entryBusy) return;
    const name = readPlayerName();
    if (!name) return;
    const roomName = el.roomNameInput
      ? el.roomNameInput.value.trim().replace(/\s+/g, ' ')
      : '';
    if (roomName.length > 32) {
      showEntryMessage('Название комнаты должно быть не длиннее 32 символов.', 'error');
      el.roomNameInput.focus();
      return;
    }

    ensureAudio();
    hideEntryMessage();
    setEntryBusy(true, 'Создаём комнату…');
    try {
      const result = await api('create', {
        method: 'POST',
        body: withAuthToken(roomName ? { name, roomName } : { name }),
      });
      startSession(result.token, result.state);
    } catch (err) {
      showEntryRequestError(err, 'Не удалось создать комнату.');
    }
  }

  async function submitJoinCode(name, rawCode) {
    const code = String(rawCode || '').trim().toUpperCase();
    if (!code) {
      showEntryMessage('Введите код комнаты.', 'error');
      el.codeInput.focus();
      return;
    }
    ensureAudio();
    hideEntryMessage();
    setEntryBusy(true, 'Ищем комнату…');
    try {
      const result = await api('join', {
        method: 'POST',
        body: withAuthToken({ name, code }),
      });
      startSession(result.token, result.state);
    } catch (err) {
      showEntryRequestError(err, 'Не удалось войти в комнату.');
    }
  }

  async function handleJoinCodeSubmit(event) {
    event.preventDefault();
    if (app.entryBusy) return;
    const name = readPlayerName();
    if (!name) return;
    await submitJoinCode(name, el.codeInput ? el.codeInput.value : '');
  }

  // ---------- Список открытых комнат ----------

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function stopRoomsPolling() {
    if (app.roomsTimer) {
      window.clearTimeout(app.roomsTimer);
      app.roomsTimer = null;
    }
    app.roomsPollSeq += 1;
  }

  function startRoomsPolling() {
    stopRoomsPolling();
    if (app.token || document.hidden || app.currentScreen !== 'entry') return;
    const seq = app.roomsPollSeq;
    const active = () => (
      seq === app.roomsPollSeq
      && !app.token
      && !document.hidden
      && app.currentScreen === 'entry'
    );
    const tick = async () => {
      app.roomsTimer = null;
      if (!active()) return;
      await loadRooms();
      if (!active()) return;
      app.roomsTimer = window.setTimeout(tick, app.roomsError ? 7000 : 4000);
    };
    tick();
  }

  function renderRooms(rooms) {
    if (!el.roomsList) return;
    if (!Array.isArray(rooms) || !rooms.length) {
      el.roomsList.innerHTML = '<p class="rooms-empty">Пока нет открытых комнат. Создайте свою — и она появится в списке!</p>';
      return;
    }
    el.roomsList.innerHTML = rooms.map((room) => {
      const code = String(room.code || room.table || '').toUpperCase();
      const safeCode = escapeHtml(code);
      const title = escapeHtml(room.name || room.room_name || `Комната ${code}`);
      const players = Array.isArray(room.players) ? room.players : [];
      const host = players[0] ? escapeHtml(players[0].name || 'Игрок') : 'Игрок';
      const count = `${players.length}/2`;
      return `<button type="button" class="room-item" data-room-code="${safeCode}" aria-label="Войти в комнату ${safeCode} — ${title}">`
        + `<span class="room-item-code">${safeCode}</span>`
        + `<span class="room-item-body"><strong>${title}</strong>`
        + `<span class="room-item-meta">Хозяин: ${host} · ${count} игрока · ждём соперника</span></span>`
        + '<span class="room-item-join">Войти</span>'
        + '</button>';
    }).join('');
  }

  function roomsSignatureOf(rooms) {
    if (!Array.isArray(rooms)) return '[]';
    return JSON.stringify(rooms.map((room) => [
      room.code || room.table,
      room.name || room.room_name,
      room.phase,
      (Array.isArray(room.players) ? room.players : []).map((p) => [p.name, p.online, p.ready]),
    ]));
  }

  async function loadRooms() {
    if (!el.roomsList) return;
    try {
      const payload = await api('rooms');
      app.roomsError = false;
      const rooms = Array.isArray(payload.rooms) ? payload.rooms : [];
      app.rooms = rooms;
      const signature = roomsSignatureOf(rooms);
      if (signature !== app.roomsSignature) {
        app.roomsSignature = signature;
        renderRooms(rooms);
      }
      if (el.roomsStatus) {
        el.roomsStatus.hidden = true;
        el.roomsStatus.textContent = '';
      }
    } catch (_) {
      app.roomsError = true;
      if (!app.rooms.length) {
        el.roomsList.innerHTML = '<p class="rooms-empty">Не удалось загрузить комнаты. Проверьте связь с сервером.</p>';
        app.roomsSignature = '';
      }
      if (el.roomsStatus) {
        el.roomsStatus.hidden = false;
        el.roomsStatus.textContent = 'Список комнат временно недоступен — попробуем обновить автоматически.';
      }
    }
  }

  function onRoomsListClick(event) {
    const item = event.target.closest('[data-room-code]');
    if (!item || app.entryBusy) return;
    const code = item.dataset.roomCode || '';
    if (el.codeInput) el.codeInput.value = code;
    const name = readPlayerName();
    if (!name) return;
    submitJoinCode(name, code);
  }

  function startSession(token, state) {
    stopRoomsPolling();
    app.token = token;
    storage.set(sessionStorage, TOKEN_KEY, token);
    app.state = null;
    app.round = null;
    app.busy = false;
    resetPlacement();
    setState(state, { initial: true });
    setConnection(true);
    if (app.state && app.state.you) {
      storage.set(localStorage, NAME_KEY, app.state.you.name);
    }
    if (app.state && app.state.table) syncTableUrl(app.state.table);
    startPolling(token);
  }

  async function restoreSession(savedToken, savedName) {
    showEntry();
    setEntryBusy(true, 'Восстанавливаем партию…');
    try {
      const result = await api('join', {
        method: 'POST',
        body: withAuthToken({ name: accountName() || savedName || 'Игрок' }),
        token: savedToken,
      });
      startSession(result.token, result.state);
    } catch (err) {
      setEntryBusy(false);
      if (err.network) {
        showEntryMessage('Сервер недоступен. Запустите его командой python3 server.py и попробуйте снова.', 'error');
        return;
      }
      storage.remove(sessionStorage, TOKEN_KEY);
      if (err.status === 409) {
        showEntryMessage('Стол уже занят двумя игроками. Попробуйте войти позже, когда один из них выйдет.', 'error');
      } else {
        showEntryMessage(err.message || 'Не удалось восстановить партию.', 'error');
      }
    }
  }

  function handleSessionLost(message) {
    const previous = app.state;
    if (previous && previous.you && previous.you.name) el.nameInput.value = previous.you.name;
    app.token = null;
    stopPolling();
    storage.remove(sessionStorage, TOKEN_KEY);
    app.state = null;
    app.round = null;
    app.busy = false;
    resetPlacement();
    hideResultModal();
    setConnection(true);
    const notice = message || 'Сессия завершена. Войдите снова.';
    showEntry(notice, 'info');
    // Сообщение в форме может оказаться ниже первого экрана на телефоне.
    showToast(notice);
  }

  async function leaveGame() {
    const state = app.state;
    if (state && state.phase === 'battle' && !state.result) {
      const agreed = window.confirm('Выйти из партии? В бою это засчитается как поражение.');
      if (!agreed) return;
    }
    const token = app.token;
    if (!token) {
      showEntry();
      return;
    }
    if (state && state.you) el.nameInput.value = state.you.name;

    app.token = null;
    stopPolling();
    storage.remove(sessionStorage, TOKEN_KEY);
    app.state = null;
    app.round = null;
    resetPlacement();
    hideResultModal();
    setConnection(true);
    syncTableUrl('');
    showEntry();

    try {
      await api('leave', { method: 'POST', body: {}, token });
    } catch (_) { /* клиент уже вышел; ошибка сети не должна мешать */ }
  }

  // ---------- Общий адрес для второго игрока ----------

  function isLocalHost(url) {
    try {
      const host = new URL(url).hostname;
      return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]';
    } catch (_) {
      return false;
    }
  }

  function withBase(origin) {
    try {
      const url = new URL(origin);
      url.pathname = basePath();
      url.search = '';
      url.hash = '';
      return url.toString();
    } catch (_) {
      return origin;
    }
  }

  function getShareUrls() {
    const here = withBase(window.location.origin);
    const local = isLocalHost(here);
    const urls = [];
    if (!local) urls.push(here);
    for (const raw of app.serverUrls) {
      const url = withBase(raw);
      if (!isLocalHost(url) && !urls.includes(url)) urls.push(url);
    }
    if (local) urls.push(here);
    return urls;
  }

  async function loadServerInfo() {
    try {
      const info = await api('info');
      if (info && Array.isArray(info.urls)) {
        app.serverUrls = info.urls.filter((url) => typeof url === 'string');
        if (app.state && app.state.phase === 'waiting') renderWaiting(app.state);
      }
    } catch (_) { /* останется адрес из адресной строки */ }
  }

  function renderWaiting(state) {
    el.waitingName.textContent = state.you.name;
    const urls = getShareUrls();
    if (!urls.length) urls.push(withBase(window.location.origin));
    const tableCode = state.table ? String(state.table) : '';
    const roomName = state.room_name || (tableCode ? `Комната ${tableCode}` : 'Комната');
    if (el.waitingRoomName) el.waitingRoomName.textContent = roomName;
    el.shareUrl.textContent = tableCode
      ? `${urls[0]}?code=${encodeURIComponent(tableCode)}`
      : urls[0];
    if (el.waitingCode) {
      el.waitingCode.hidden = !tableCode;
      el.waitingCode.textContent = tableCode ? `Код комнаты: ${tableCode}` : '';
    }

    if (isLocalHost(urls[0])) {
      const examplePort = window.location.port ? ':' + window.location.port : '';
      el.shareHint.textContent = `Это адрес для этого же компьютера. Чтобы подключить телефон или другой ноутбук, нужен адрес вида 192.168.…${examplePort} — проверьте, что устройства в одной сети, и при необходимости перезапустите сервер. Также друг может ввести код комнаты на экране входа.`;
    } else {
      el.shareHint.textContent = 'Откройте этот адрес на втором устройстве в той же Wi‑Fi или локальной сети или введите код комнаты на экране входа. Устанавливать ничего не нужно.';
    }

    const alternatives = urls
      .slice(1)
      .filter((url) => !isLocalHost(urls[0]) || !isLocalHost(url));
    if (alternatives.length) {
      el.shareAlts.hidden = false;
      el.shareAlts.textContent = 'Другие адреса: ' + alternatives.join(' · ');
    } else {
      el.shareAlts.hidden = true;
      el.shareAlts.textContent = '';
    }

    if (el.waitingPlayers) {
      const players = Array.isArray(state.players) ? state.players : [];
      const slots = [players[0] || null, players[1] || null];
      el.waitingPlayers.innerHTML = slots.map((player, index) => {
        if (!player) {
          return `<div class="lobby-player is-empty">`
            + `<span class="lobby-seat">${index + 1}</span>`
            + `<span class="lobby-player-copy"><strong>Ожидаем второго игрока…</strong>`
            + '<span>Расстановка начнётся автоматически, как только соперник войдёт.</span></span>'
            + '</div>';
        }
        const isYou = player.seat === state.you.seat;
        const who = isYou ? 'Вы' : 'Соперник';
        const statusText = !player.online ? 'не в сети' : (player.ready ? 'флот готов' : 'в лобби');
        const stateClass = !player.online ? ' is-offline' : (player.ready ? ' is-ready' : ' is-online');
        return `<div class="lobby-player${stateClass}">`
          + `<span class="lobby-seat">${index + 1}</span>`
          + `<span class="lobby-player-copy"><strong>${escapeHtml(player.name)}</strong>`
          + `<span>${who} · ${statusText}</span></span>`
          + `<span class="lobby-badge">${player.ready ? 'готов' : (player.online ? 'в лобби' : 'не в сети')}</span>`
          + '</div>';
      }).join('');
    }
    if (el.waitingStatus) {
      const filled = Array.isArray(state.players)
        ? state.players.filter(Boolean).length
        : 1;
      el.waitingStatus.textContent = `${filled} из 2 игроков в комнате · расстановка начнётся автоматически.`;
    }
  }

  async function copyPrimaryUrl() {
    const text = el.shareUrl.textContent || '';
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (_) { copied = false; }

    if (!copied) {
      try {
        const area = document.createElement('textarea');
        area.value = text;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        copied = document.execCommand('copy');
        area.remove();
      } catch (_) { copied = false; }
    }

    if (copied) showToast('Адрес скопирован', 'success');
    else showToast('Не удалось скопировать — выделите адрес вручную', 'error');
  }

  // ---------- Расстановка ----------

  function nameCell(cell) {
    return LETTERS[cell % 10] + (Math.floor(cell / 10) + 1);
  }

  function shipCellsRaw(anchor, size, orientation) {
    const row = Math.floor(anchor / 10);
    const col = anchor % 10;
    const cells = [];
    let inBounds = true;
    for (let step = 0; step < size; step += 1) {
      const r = row + (orientation === 'v' ? step : 0);
      const c = col + (orientation === 'h' ? step : 0);
      if (r < 10 && c < 10) cells.push(r * 10 + c);
      else inBounds = false;
    }
    return { cells, inBounds };
  }

  function placementCheck(anchor, size, orientation, fleet) {
    const raw = shipCellsRaw(anchor, size, orientation);
    if (!raw.inBounds) return { cells: raw.cells, valid: false, reason: 'bounds' };
    for (const ship of fleet) {
      for (const existing of ship) {
        for (const cell of raw.cells) {
          if (cell === existing || NEIGHBORS[cell].includes(existing)) {
            return { cells: raw.cells, valid: false, reason: 'touch' };
          }
        }
      }
    }
    return { cells: raw.cells, valid: true, reason: null };
  }

  function boardCells(buildCell) {
    let html = '<span class="cell label corner" aria-hidden="true"></span>';
    for (let col = 0; col < 10; col += 1) {
      html += `<span class="cell label" aria-hidden="true">${LETTERS[col]}</span>`;
    }
    for (let row = 0; row < 10; row += 1) {
      html += `<span class="cell label" aria-hidden="true">${row + 1}</span>`;
      for (let col = 0; col < 10; col += 1) html += buildCell(row * 10 + col);
    }
    return html;
  }

  function fleetCounts(fleet) {
    const counts = { 1: 0, 2: 0, 3: 0, 4: 0 };
    for (const ship of fleet) counts[ship.length] = (counts[ship.length] || 0) + 1;
    return counts;
  }

  function remainingCounts(fleet) {
    const counts = fleetCounts(fleet);
    return {
      4: SIZE_COUNTS[4] - counts[4],
      3: SIZE_COUNTS[3] - counts[3],
      2: SIZE_COUNTS[2] - counts[2],
      1: SIZE_COUNTS[1] - counts[1],
    };
  }

  function ensureSelection(remaining) {
    if (app.selectedSize && remaining[app.selectedSize] > 0) return;
    app.selectedSize = [4, 3, 2, 1].find((size) => remaining[size] > 0) || null;
  }

  function placementFleet(state) {
    return state.you.ready ? state.boards.own.fleet : app.localFleet;
  }

  function renderPalette(remaining) {
    let html = '';
    for (const size of [4, 3, 2, 1]) {
      const count = remaining[size];
      const selected = app.selectedSize === size && count > 0;
      const label = `${size}-палубный корабль, осталось ${count}`;
      html += `<button type="button" class="fleet-chip${selected ? ' is-selected' : ''}" data-size="${size}" ${count <= 0 ? 'disabled' : ''} aria-pressed="${selected}" aria-label="${label}"><span class="mini-ship" aria-hidden="true">${'<i></i>'.repeat(size)}</span><span class="fleet-chip-count">×${count}</span></button>`;
    }
    el.fleetPalette.innerHTML = html;
  }

  function renderPlacement(state) {
    if (el.placementRoom) {
      const code = state.table ? String(state.table) : '';
      el.placementRoom.hidden = !code;
      if (code) {
        const roomName = state.room_name ? ` · ${state.room_name}` : '';
        el.placementRoom.textContent = `Комната ${code}${roomName}`;
      } else {
        el.placementRoom.textContent = '';
      }
    }
    const locked = Boolean(state.you.ready);
    const fleet = placementFleet(state);
    const remaining = remainingCounts(fleet);
    if (!locked) ensureSelection(remaining);

    const opponent = state.opponent;
    let opponentText = 'Ожидаем второго игрока…';
    let opponentClass = '';
    if (opponent) {
      if (!opponent.online) {
        opponentText = `${opponent.name} не в сети`;
        opponentClass = ' is-offline';
      } else if (opponent.ready) {
        opponentText = `${opponent.name}: флот готов`;
        opponentClass = ' is-ready';
      } else {
        opponentText = `${opponent.name} расставляет корабли…`;
      }
    }
    el.placementOpponent.textContent = opponentText;
    el.placementOpponentWrap.className = 'opponent-pill' + opponentClass;

    const shipAt = new Map();
    fleet.forEach((ship, index) => {
      for (const cell of ship) shipAt.set(cell, index);
    });
    el.placementBoard.innerHTML = boardCells((cell) => {
      const hasShip = shipAt.has(cell);
      const classes = 'cell' + (hasShip ? ' ship' : '');
      const label = `Клетка ${nameCell(cell)}` + (hasShip ? ', корабль' : ', пусто');
      if (locked) return `<span class="${classes}" role="img" aria-label="${label}"></span>`;
      return `<button type="button" class="${classes}" data-cell="${cell}" aria-label="${label}"></button>`;
    });

    const message = app.placementMsg || { text: '', type: '' };
    el.placementMsg.hidden = !message.text;
    el.placementMsg.textContent = message.text || '';
    el.placementMsg.className = 'form-msg' + (message.type === 'info' ? ' is-info' : message.type === 'ok' ? ' is-ok' : '');

    if (locked) {
      el.placementControls.hidden = true;
      el.placementReadyPanel.hidden = false;
      if (opponent && opponent.ready) el.readyText.textContent = 'Соперник готов. Начинаем бой…';
      else if (opponent) el.readyText.textContent = `Ждём, пока ${opponent.name} расставит корабли…`;
      else el.readyText.textContent = 'Ждём второго игрока…';
    } else {
      el.placementControls.hidden = false;
      el.placementReadyPanel.hidden = true;
      renderPalette(remaining);
      el.fleetRemaining.textContent = `${fleet.length} из 10`;
      el.btnReady.disabled = fleet.length !== 10;
      el.btnRandom.disabled = false;
      el.btnClear.disabled = fleet.length === 0;
      el.btnRotate.disabled = false;
      el.orientationIndicator.textContent = app.orientation === 'h' ? 'вправо →' : 'вниз ↓';
    }

    const showOffline = Boolean(opponent && !opponent.online && state.can_release_opponent);
    el.placementOffline.hidden = !showOffline;
    updatePlacementPreview();
  }

  function updatePlacementPreview() {
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;

    const board = el.placementBoard;
    board.querySelectorAll('.preview-ok, .preview-bad').forEach((node) => {
      node.classList.remove('preview-ok', 'preview-bad');
    });
    if (app.hoverCell === null || !app.selectedSize) return;

    const check = placementCheck(app.hoverCell, app.selectedSize, app.orientation, app.localFleet);
    const cssClass = check.valid ? 'preview-ok' : 'preview-bad';
    for (const cell of check.cells) {
      const node = board.querySelector(`[data-cell="${cell}"]`);
      if (node) node.classList.add(cssClass);
    }
  }

  function rotateOrientation() {
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;
    app.orientation = app.orientation === 'h' ? 'v' : 'h';
    app.placementMsg = { text: '', type: '' };
    render();
  }

  function onPlacementClick(event) {
    const target = event.target.closest('[data-cell]');
    if (!target) return;
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;

    const cell = Number(target.dataset.cell);
    const existingIndex = app.localFleet.findIndex((ship) => ship.includes(cell));
    if (existingIndex >= 0) {
      const [removed] = app.localFleet.splice(existingIndex, 1);
      app.selectedSize = removed.length;
      app.placementMsg = { text: '', type: '' };
      app.hoverCell = null;
      ensureAudio();
      playTone(300, 0.05, 'triangle', 0.025);
      render();
      return;
    }

    if (!app.selectedSize) {
      app.placementMsg = { text: 'Все корабли расставлены. Нажмите «Готов к бою» или уберите корабль, чтобы переставить.', type: 'info' };
      render();
      return;
    }

    const check = placementCheck(cell, app.selectedSize, app.orientation, app.localFleet);
    if (!check.valid) {
      app.placementMsg = {
        text: check.reason === 'bounds'
          ? 'Корабль не помещается: поверните его или выберите клетку левее / выше.'
          : 'Корабли не должны касаться друг друга, даже углами.',
        type: '',
      };
      render();
      return;
    }

    app.localFleet.push(check.cells);
    app.placementMsg = { text: '', type: '' };
    app.hoverCell = null;
    ensureAudio();
    playTone(520, 0.055, 'sine', 0.03);
    ensureSelection(remainingCounts(app.localFleet));
    render();
  }

  function onPlacementPointerMove(event) {
    if (event.pointerType === 'touch') return;
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;
    const target = event.target.closest('[data-cell]');
    const cell = target ? Number(target.dataset.cell) : null;
    if (cell !== app.hoverCell) {
      app.hoverCell = cell;
      updatePlacementPreview();
    }
  }

  function onPlacementPointerLeave() {
    if (app.hoverCell !== null) {
      app.hoverCell = null;
      updatePlacementPreview();
    }
  }

  function onPlacementContextMenu(event) {
    event.preventDefault();
    rotateOrientation();
  }

  function onFleetPaletteClick(event) {
    const chip = event.target.closest('[data-size]');
    if (!chip || chip.disabled) return;
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;
    app.selectedSize = Number(chip.dataset.size);
    app.placementMsg = { text: '', type: '' };
    render();
  }

  function randomFleetAction() {
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready || app.busy) return;
    ensureAudio();
    app.localFleet = generateRandomFleet();
    app.selectedSize = null;
    app.hoverCell = null;
    app.placementMsg = {
      text: 'Флот расставлен случайно. Можно переставить корабли или сразу начинать бой.',
      type: 'info',
    };
    ensureSelection(remainingCounts(app.localFleet));
    playTone(600, 0.06, 'sine', 0.03);
    render();
  }

  function clearFleetAction() {
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready || app.busy) return;
    app.localFleet = [];
    app.selectedSize = 4;
    app.hoverCell = null;
    app.placementMsg = { text: '', type: '' };
    render();
  }

  function readyAction() {
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready || app.busy) return;
    if (app.localFleet.length !== 10) {
      app.placementMsg = { text: 'Расставьте все 10 кораблей.', type: '' };
      render();
      return;
    }
    ensureAudio();
    postAction('place', { fleet: app.localFleet.map((ship) => [...ship]) });
  }

  function shuffleInPlace(items) {
    for (let i = items.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [items[i], items[j]] = [items[j], items[i]];
    }
    return items;
  }

  function canPlaceOn(occupied, cells) {
    for (const cell of cells) {
      if (occupied[cell]) return false;
      for (const neighbor of NEIGHBORS[cell]) {
        if (occupied[neighbor]) return false;
      }
    }
    return true;
  }

  function searchFleet(index, occupied, placed, counter) {
    if (index === FLEET_SPEC.length) return placed.slice();
    counter.nodes += 1;
    if (counter.nodes > 5000) return null;

    const size = FLEET_SPEC[index];
    const options = shuffleInPlace(CANDIDATES[size].slice());
    for (const cells of options) {
      if (!canPlaceOn(occupied, cells)) continue;
      for (const cell of cells) occupied[cell] = 1;
      placed.push(cells);
      const found = searchFleet(index + 1, occupied, placed, counter);
      if (found) return found;
      placed.pop();
      for (const cell of cells) occupied[cell] = 0;
    }
    return null;
  }

  function generateRandomFleet() {
    for (let attempt = 0; attempt < 25; attempt += 1) {
      const found = searchFleet(0, new Uint8Array(100), [], { nodes: 0 });
      if (found) return found.map((ship) => [...ship].sort((a, b) => a - b));
    }
    return FALLBACK_FLEET.map((ship) => [...ship]);
  }

  // ---------- Бой ----------

  function renderBattle(state) {
    const finished = state.phase === 'finished';
    const opponent = state.opponent;
    const opponentName = opponent ? opponent.name : 'Соперник';

    if (finished) {
      const won = Boolean(state.result && state.result.you_won);
      el.battleStatus.className = 'battle-status ' + (won ? 'is-you' : 'is-opp');
      el.statusIcon.innerHTML = won ? ICONS.trophy : ICONS.flag;
      el.statusTitle.textContent = won ? 'Вы победили!' : 'Партия завершена';
      if (won) {
        el.statusSub.textContent = state.result && state.result.reason === 'forfeit'
          ? 'Соперник покинул партию.'
          : 'Флот соперника потоплен.';
      } else {
        el.statusSub.textContent = 'Ваш флот потоплен.';
      }
    } else if (state.turn === 'you') {
      el.battleStatus.className = 'battle-status is-you';
      el.statusIcon.innerHTML = ICONS.crosshair;
      el.statusTitle.textContent = 'Ваш ход';
      el.statusSub.textContent = 'Выберите клетку на поле соперника. Попадание даёт ещё один выстрел.';
    } else {
      el.battleStatus.className = 'battle-status is-opp';
      el.statusIcon.innerHTML = ICONS.clock;
      el.statusTitle.textContent = 'Ход соперника';
      el.statusSub.textContent = `${opponentName} выбирает клетку на вашем поле…`;
    }

    const own = state.boards.own;
    const ownShipCells = new Map();
    own.fleet.forEach((ship, index) => {
      const isSunk = Boolean(own.sunk[index]);
      for (const cell of ship) ownShipCells.set(cell, isSunk);
    });
    const ownHits = new Set(own.hits);
    const ownMisses = new Set(own.misses);
    el.ownBoard.innerHTML = boardCells((cell) => {
      const isShip = ownShipCells.has(cell);
      const isHit = ownHits.has(cell);
      const isSunk = isShip && ownShipCells.get(cell) === true && isHit;
      const isMiss = !isShip && ownMisses.has(cell);
      const classes = ['cell'];
      if (isShip) classes.push('ship');
      if (isHit) classes.push('hit');
      if (isSunk) classes.push('sunk-cell');
      if (isMiss) classes.push('miss');
      const meaning = isSunk ? 'корабль потоплен'
        : isHit ? 'попадание'
          : isMiss ? 'мимо'
            : isShip ? 'корабль' : 'пусто';
      return `<span class="${classes.join(' ')}" role="img" aria-label="Клетка ${nameCell(cell)}: ${meaning}"></span>`;
    });

    const enemy = state.boards.enemy;
    const enemyHits = new Set(enemy.hits);
    const enemyMisses = new Set(enemy.misses);
    const sunkCells = new Set();
    enemy.sunk.forEach((ship) => { for (const cell of ship) sunkCells.add(cell); });
    const revealedCells = new Set();
    enemy.fleet.forEach((ship) => { for (const cell of ship) revealedCells.add(cell); });
    const canShoot = state.phase === 'battle' && state.turn === 'you';

    el.enemyBoard.innerHTML = boardCells((cell) => {
      const isHit = enemyHits.has(cell);
      const isMiss = enemyMisses.has(cell);
      const isSunk = sunkCells.has(cell);
      const isRevealed = revealedCells.has(cell) && !isHit && !isSunk;
      const classes = ['cell'];
      if (isSunk) classes.push('sunk-cell');
      else if (isHit) classes.push('hit');
      else if (isMiss) classes.push('miss');
      else if (isRevealed) classes.push('revealed-ship');

      const shot = isHit || isMiss || isSunk;
      const meaning = isSunk ? 'корабль потоплен'
        : isHit ? 'попадание'
          : isMiss ? 'мимо'
            : isRevealed ? 'корабль соперника' : 'не обстреляно';
      const label = `Клетка ${nameCell(cell)}: ${meaning}`;
      if (canShoot && !shot) {
        return `<button type="button" class="${classes.join(' ')}" data-cell="${cell}" aria-label="${label}"></button>`;
      }
      return `<span class="${classes.join(' ')}" role="img" aria-label="${label}"></span>`;
    });

    const ownLost = own.sunk.filter(Boolean).length;
    el.ownMeta.textContent = `Потоплено ${ownLost} из 10`;
    el.enemyMeta.textContent = `Потоплено ${enemy.sunk.length} из 10`;

    renderLog(state.log || []);

    const showOffline = Boolean(state.phase === 'battle' && opponent && !opponent.online && state.can_release_opponent);
    el.battleOffline.hidden = !showOffline;
    if (showOffline) {
      el.battleOfflineText.textContent = `${opponentName} не в сети. Можно подождать возвращения или освободить место для нового игрока.`;
    }

    applyBattleTab();
  }

  function renderLog(log) {
    if (!log.length) {
      el.moveLog.innerHTML = '<span class="move-log-empty">История выстрелов появится здесь.</span>';
      return;
    }
    el.moveLog.innerHTML = log.slice(-8).reverse().map((entry) => {
      const who = entry.by === 'you' ? 'Вы' : 'Соперник';
      const outcome = entry.result === 'sunk' ? 'потоплен' : entry.result === 'hit' ? 'попадание' : 'мимо';
      const extra = entry.result === 'hit' ? ' is-hit' : entry.result === 'sunk' ? ' is-sunk' : '';
      return `<span class="log-chip${extra}"><span class="log-mark" aria-hidden="true"></span><span class="log-who">${who}</span> ${nameCell(entry.cell)} · ${outcome}</span>`;
    }).join('');
  }

  function applyBattleTab() {
    el.battleBoards.dataset.tab = app.battleTab;
    for (const button of el.battleTabs.querySelectorAll('[data-tab]')) {
      const active = button.dataset.tab === app.battleTab;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
    }
  }

  function onBattleTabsClick(event) {
    const button = event.target.closest('[data-tab]');
    if (!button) return;
    app.battleTab = button.dataset.tab === 'own' ? 'own' : 'enemy';
    applyBattleTab();
  }

  function onEnemyBoardClick(event) {
    const target = event.target.closest('[data-cell]');
    if (!target) return;
    const state = app.state;
    if (!state || state.phase !== 'battle' || state.turn !== 'you' || app.busy) return;
    const cell = Number(target.dataset.cell);
    if (!Number.isInteger(cell)) return;
    ensureAudio();
    postAction('shot', { cell });
  }

  // ---------- Результат партии ----------

  function showResultModal(state) {
    const result = state.result;
    if (!result) return;

    const won = Boolean(result.you_won);
    el.resultCard.classList.toggle('is-win', won);
    el.resultCard.classList.toggle('is-lose', !won);
    el.resultEmblem.innerHTML = won ? ICONS.trophy : ICONS.lose;
    el.resultTitle.textContent = won ? 'Победа!' : 'Поражение';

    if (won) {
      el.resultText.textContent = result.reason === 'forfeit'
        ? `${result.loser_name} покинул партию — вы победили.`
        : `Флот соперника (${result.loser_name}) полностью потоплен. Отличная работа!`;
    } else {
      el.resultText.textContent = `Победил ${result.winner_name}. Ваш флот потоплен — попробуйте взять реванш.`;
    }

    if (result.reason === 'forfeit') {
      el.resultReason.hidden = false;
      el.resultReason.textContent = won
        ? 'Техническая победа: соперник вышел из игры.'
        : 'Соперник завершил партию.';
    } else {
      el.resultReason.hidden = true;
      el.resultReason.textContent = '';
    }

    if (el.resultRoom) {
      const code = state.table ? String(state.table) : '';
      el.resultRoom.hidden = !code;
      if (code) {
        const roomName = state.room_name ? ` · ${state.room_name}` : '';
        el.resultRoom.textContent = `Комната ${code}${roomName}`;
      } else {
        el.resultRoom.textContent = '';
      }
    }

    const canRematch = Boolean(state.can_rematch);
    el.btnRematch.hidden = !canRematch;
    if (canRematch) {
      el.btnRematch.disabled = Boolean(state.rematch.you);
      el.btnRematch.textContent = state.rematch.you ? 'Ждём соперника…' : 'Реванш';
    }

    let hint = '';
    if (canRematch) {
      if (state.rematch.you) hint = 'Вы готовы к реваншу. Ждём согласия соперника.';
      else if (state.rematch.opponent) hint = 'Соперник уже хочет реванш — нажмите «Реванш».';
      else hint = 'Реванш начнётся, когда оба игрока будут готовы.';
    } else if (state.opponent) {
      hint = '';
    } else if (result.reason === 'forfeit') {
      hint = 'Соперник покинул партию. Можно сразу позвать нового игрока.';
    } else {
      hint = 'Соперник вышел. Можно позвать нового игрока.';
    }
    el.rematchHint.textContent = hint;

    if (!app.modalOpen) {
      el.resultModal.hidden = false;
      app.modalOpen = true;
      const primary = (!el.btnRematch.hidden && !el.btnRematch.disabled) ? el.btnRematch : el.btnNewOpponent;
      window.setTimeout(() => {
        if (app.modalOpen && (!document.activeElement || document.activeElement === document.body)) {
          primary.focus({ preventScroll: true });
        }
      }, 70);
    }
  }

  function hideResultModal() {
    app.modalOpen = false;
    el.resultModal.hidden = true;
  }

  function releaseOpponent() {
    const state = app.state;
    if (!state || app.busy) return;
    const opponent = state.opponent;
    const opponentName = opponent ? opponent.name : 'Соперник';
    let question;
    if (state.phase === 'finished') {
      if (opponent && opponent.online) {
        question = `Начать поиск нового соперника? ${opponentName} вернётся к экрану входа.`;
      } else if (opponent) {
        question = `Начать поиск нового соперника? ${opponentName} сейчас не в сети.`;
      } else {
        question = 'Начать поиск нового соперника?';
      }
    } else if (state.phase === 'battle') {
      question = `${opponentName} не в сети. Засчитать техническую победу и освободить место для нового игрока?`;
    } else {
      question = `${opponentName} не в сети. Освободить место и начать ждать нового игрока?`;
    }
    if (!window.confirm(question)) return;
    postAction('release-opponent', {});
  }

  // ---------- Звук ----------

  function updateSoundButton() {
    el.soundToggle.innerHTML = app.soundOn ? ICONS.soundOn : ICONS.soundOff;
    el.soundToggle.setAttribute('aria-label', app.soundOn ? 'Выключить звук' : 'Включить звук');
    el.soundToggle.title = app.soundOn ? 'Звук включён' : 'Звук выключен';
  }

  function ensureAudio() {
    if (!app.soundOn) return null;
    try {
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtor) return null;
      if (!app.audio) app.audio = new AudioCtor();
      if (app.audio.state === 'suspended') app.audio.resume().catch(() => {});
      return app.audio;
    } catch (_) {
      return null;
    }
  }

  function playTone(frequency, duration, type = 'sine', volume = 0.04, delay = 0) {
    if (!app.soundOn) return;
    const context = ensureAudio();
    if (!context) return;
    try {
      const start = context.currentTime + delay;
      const length = Math.max(0.03, duration);
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      oscillator.type = type;
      oscillator.frequency.setValueAtTime(frequency, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(Math.max(0.0002, volume), start + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + length);
      oscillator.connect(gain);
      gain.connect(context.destination);
      oscillator.start(start);
      oscillator.stop(start + length + 0.03);
    } catch (_) { /* звук не критичен для игры */ }
  }

  function toggleSound() {
    app.soundOn = !app.soundOn;
    storage.set(localStorage, SOUND_KEY, app.soundOn ? '1' : '0');
    updateSoundButton();
    if (app.soundOn) {
      ensureAudio();
      playTone(660, 0.09, 'sine', 0.04);
    }
  }

  function playShot(entry) {
    if (!app.soundOn) return;
    const mine = entry.by === 'you';
    if (entry.result === 'miss') {
      playTone(mine ? 230 : 170, 0.06, 'triangle', mine ? 0.028 : 0.018);
    } else if (entry.result === 'hit') {
      playTone(440, 0.09, 'sine', 0.05);
      playTone(660, 0.12, 'sine', 0.035, 0.055);
    } else if (entry.result === 'sunk') {
      [330, 440, 660].forEach((frequency, index) => {
        playTone(frequency, index === 2 ? 0.24 : 0.1, 'sine', 0.045, index * 0.07);
      });
    }
  }

  function playFinish(won) {
    if (!app.soundOn) return;
    const notes = won ? [392, 523, 659, 784] : [330, 277, 220, 165];
    notes.forEach((frequency, index) => {
      playTone(
        frequency,
        index === notes.length - 1 ? 0.42 : 0.17,
        won ? 'sine' : 'triangle',
        0.05,
        0.25 + index * 0.14,
      );
    });
  }

  function detectSounds(prev, next, silent) {
    if (next.phase === 'battle') {
      const last = next.log && next.log.length ? next.log[next.log.length - 1] : null;
      const key = last ? `${next.round}:${last.by}:${last.cell}` : null;
      if (last && !silent && prev && prev.round === next.round && key !== app.lastSoundKey) {
        playShot(last);
      }
      app.lastSoundKey = key;
    }
    if (!silent && prev && prev.round === next.round && prev.phase === 'battle' && next.phase === 'finished' && next.result) {
      playFinish(Boolean(next.result.you_won));
    }
  }

  // ---------- События и запуск ----------

  function onKeyDown(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const key = (event.key || '').toLowerCase();
    if (key !== 'r' && key !== 'к') return;
    const target = event.target;
    const tag = target && target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || (target && target.isContentEditable)) return;
    const state = app.state;
    if (!state || state.phase !== 'placement' || state.you.ready) return;
    event.preventDefault();
    rotateOrientation();
  }

  function onVisibilityChange() {
    if (document.hidden) {
      // Список комнат не нужен в фоне; игровой long-poll оставляем, чтобы
      // не пропустить ход и не выглядеть отключённым для соперника.
      stopRoomsPolling();
      return;
    }
    if (app.token) {
      startPolling(app.token);
    } else if (app.currentScreen === 'entry') {
      startRoomsPolling();
    }
  }

  function cacheElements() {
    const byId = (id) => document.getElementById(id);
    el.screens = {
      entry: byId('screen-entry'),
      waiting: byId('screen-waiting'),
      placement: byId('screen-placement'),
      battle: byId('screen-battle'),
    };
    Object.assign(el, {
      topbar: byId('topbar'),
      topbarRoom: byId('topbar-room'),
      topbarRoomCode: byId('topbar-room-code'),
      netStatus: byId('net-status'),
      netText: byId('net-text'),
      soundToggle: byId('sound-toggle'),
      btnLeave: byId('btn-leave'),
      createForm: byId('create-form'),
      roomNameInput: byId('room-name-input'),
      btnCreate: byId('btn-create'),
      btnCreateText: byId('btn-create-text'),
      joinCodeForm: byId('join-code-form'),
      codeInput: byId('code-input'),
      btnJoinCode: byId('btn-join-code'),
      joinForm: byId('join-form'),
      nameInput: byId('name-input'),
      btnJoin: byId('btn-join'),
      btnJoinText: byId('btn-join-text'),
      entryMessage: byId('entry-message'),
      roomsList: byId('rooms-list'),
      roomsStatus: byId('rooms-status'),
      btnRefreshRooms: byId('btn-refresh-rooms'),
      waitingName: byId('waiting-name'),
      waitingRoomName: byId('waiting-room-name'),
      waitingPlayers: byId('waiting-players'),
      waitingStatus: byId('waiting-status'),
      shareUrl: byId('share-url'),
      waitingCode: byId('waiting-code'),
      btnCopyUrl: byId('btn-copy-url'),
      shareHint: byId('share-hint'),
      shareAlts: byId('share-alts'),
      placementOpponentWrap: byId('placement-opponent-wrap'),
      placementOpponent: byId('placement-opponent'),
      placementRoom: byId('placement-room'),
      placementBoard: byId('placement-board'),
      placementControls: byId('placement-controls'),
      placementReadyPanel: byId('placement-ready-panel'),
      readyText: byId('ready-text'),
      fleetRemaining: byId('fleet-remaining'),
      fleetPalette: byId('fleet-palette'),
      placementMsg: byId('placement-msg'),
      btnRotate: byId('btn-rotate'),
      btnRandom: byId('btn-random'),
      btnClear: byId('btn-clear'),
      btnReady: byId('btn-ready'),
      orientationIndicator: byId('orientation-indicator'),
      placementOffline: byId('placement-offline'),
      btnReleasePlacement: byId('btn-release-placement'),
      battleStatus: byId('battle-status'),
      statusIcon: byId('status-icon'),
      statusTitle: byId('status-title'),
      statusSub: byId('status-sub'),
      battleTabs: byId('battle-tabs'),
      battleBoards: byId('battle-boards'),
      ownBoard: byId('own-board'),
      ownMeta: byId('own-meta'),
      enemyBoard: byId('enemy-board'),
      enemyMeta: byId('enemy-meta'),
      moveLog: byId('move-log'),
      battleOffline: byId('battle-offline'),
      battleOfflineText: byId('battle-offline-text'),
      btnReleaseBattle: byId('btn-release-battle'),
      resultModal: byId('result-modal'),
      resultCard: byId('result-card'),
      resultEmblem: byId('result-emblem'),
      resultTitle: byId('result-title'),
      resultText: byId('result-text'),
      resultReason: byId('result-reason'),
      resultRoom: byId('result-room'),
      btnRematch: byId('btn-rematch'),
      btnNewOpponent: byId('btn-new-opponent'),
      rematchHint: byId('rematch-hint'),
      btnResultLeave: byId('btn-result-leave'),
      toast: byId('toast'),
    });
  }

  function bindEvents() {
    el.joinForm.addEventListener('submit', handleJoinSubmit);
    if (el.createForm) el.createForm.addEventListener('submit', handleCreateSubmit);
    if (el.joinCodeForm) el.joinCodeForm.addEventListener('submit', handleJoinCodeSubmit);
    el.nameInput.addEventListener('input', () => {
      if (!el.entryMessage.hidden) hideEntryMessage();
    });
    if (el.codeInput) {
      el.codeInput.addEventListener('input', () => {
        el.codeInput.value = el.codeInput.value.toUpperCase().replace(/\s+/g, '');
        if (!el.entryMessage.hidden) hideEntryMessage();
      });
      el.codeInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          if (el.joinCodeForm) el.joinCodeForm.requestSubmit
            ? el.joinCodeForm.requestSubmit()
            : handleJoinCodeSubmit(event);
        }
      });
    }
    if (el.roomNameInput) {
      el.roomNameInput.addEventListener('input', () => {
        if (!el.entryMessage.hidden) hideEntryMessage();
      });
    }
    if (el.roomsList) el.roomsList.addEventListener('click', onRoomsListClick);
    if (el.btnRefreshRooms) {
      el.btnRefreshRooms.addEventListener('click', () => {
        if (app.entryBusy) return;
        loadRooms();
      });
    }
    el.btnLeave.addEventListener('click', leaveGame);
    el.soundToggle.addEventListener('click', toggleSound);
    el.btnCopyUrl.addEventListener('click', copyPrimaryUrl);

    el.btnRotate.addEventListener('click', rotateOrientation);
    el.btnRandom.addEventListener('click', randomFleetAction);
    el.btnClear.addEventListener('click', clearFleetAction);
    el.btnReady.addEventListener('click', readyAction);
    el.fleetPalette.addEventListener('click', onFleetPaletteClick);
    el.btnReleasePlacement.addEventListener('click', releaseOpponent);

    el.placementBoard.addEventListener('click', onPlacementClick);
    el.placementBoard.addEventListener('pointermove', onPlacementPointerMove);
    el.placementBoard.addEventListener('pointerleave', onPlacementPointerLeave);
    el.placementBoard.addEventListener('contextmenu', onPlacementContextMenu);

    el.enemyBoard.addEventListener('click', onEnemyBoardClick);
    el.battleTabs.addEventListener('click', onBattleTabsClick);
    el.btnReleaseBattle.addEventListener('click', releaseOpponent);

    el.btnRematch.addEventListener('click', () => {
      ensureAudio();
      postAction('rematch', {});
    });
    el.btnNewOpponent.addEventListener('click', releaseOpponent);
    el.btnResultLeave.addEventListener('click', leaveGame);

    window.addEventListener('keydown', onKeyDown);
    document.addEventListener('visibilitychange', onVisibilityChange);
  }

  function init() {
    cacheElements();
    app.soundOn = storage.get(localStorage, SOUND_KEY) !== '0';
    updateSoundButton();
    bindEvents();
    loadServerInfo();

    const savedName = accountName() || storage.get(localStorage, NAME_KEY) || '';
    const savedToken = storage.get(sessionStorage, TOKEN_KEY);
    el.nameInput.value = savedName;
    const linkCode = requestedTable();
    if (linkCode && el.codeInput) el.codeInput.value = linkCode;

    if (savedToken) {
      restoreSession(savedToken, savedName);
      return;
    }

    showEntry();
    const finePointer = !window.matchMedia || window.matchMedia('(pointer: fine)').matches;
    if (finePointer) el.nameInput.focus({ preventScroll: true });
  }

  init();
})();
