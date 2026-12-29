function basePath() {
  const path = location.pathname;
  return path.endsWith("/") ? path : path.slice(0, path.lastIndexOf("/") + 1);
}

(() => {
  "use strict";

  const GRID_W = 28;
  const GRID_H = 18;
  // Буфер отрисовки: картинка показывает прошлое серверного времени,
  // чтобы сглаживать неравномерное прибытие снимков по сети.
  const RENDER_DELAY = 0.09;
  const MAX_EXTRAPOLATION = 0.045;
  const $ = (id) => document.getElementById(id);

  const dom = {
    canvas: $("arena"),
    hud: $("hud"),
    hudRoom: $("hud-room"),
    hudMatch: $("hud-match"),
    hudMode: $("hud-mode"),
    hudMap: $("hud-map"),
    pingPill: $("ping-pill"),
    soundBtn: $("sound-btn"),
    hudLeave: $("hud-leave"),
    scoreboard: $("scoreboard"),
    killfeed: $("killfeed"),
    battleBanner: $("battle-banner"),
    respawnNote: $("respawn-note"),
    screenHome: $("screen-home"),
    nameInput: $("name-input"),
    roomNameInput: $("room-name-input"),
    homeMaps: $("home-maps"),
    homeMapDesc: $("home-map-desc"),
    createBtn: $("create-btn"),
    roomsList: $("rooms-list"),
    roomsCount: $("rooms-count"),
    roomInput: $("room-input"),
    joinBtn: $("join-btn"),
    homeError: $("home-error"),
    serverDot: $("server-dot"),
    serverStatus: $("server-status"),
    screenLobby: $("screen-lobby"),
    lobbyName: $("lobby-name"),
    lobbyCode: $("lobby-code"),
    copyLink: $("copy-link"),
    lobbyPlayers: $("lobby-players"),
    lobbyHint: $("lobby-hint"),
    modeButtons: $("mode-buttons"),
    modeHint: $("mode-hint"),
    lobbyMaps: $("lobby-maps"),
    lobbyMapDesc: $("lobby-map-desc"),
    lobbyMapHint: $("lobby-map-hint"),
    addBot: $("add-bot"),
    lobbyBots: $("lobby-bots"),
    readyBtn: $("ready-btn"),
    lobbyLeave: $("lobby-leave"),
    screenResult: $("screen-result"),
    resultKicker: $("result-kicker"),
    resultTitle: $("result-title"),
    resultSubtitle: $("result-subtitle"),
    resultTable: $("result-table"),
    resultReadyNote: $("result-ready-note"),
    resultReady: $("result-ready"),
    resultLeave: $("result-leave"),
    countdownOverlay: $("countdown-overlay"),
    countdownNumber: $("countdown-number"),
    countdownNote: $("countdown-note"),
    disconnectOverlay: $("disconnect-overlay"),
    disconnectText: $("disconnect-text"),
    disconnectLeave: $("disconnect-leave"),
    toast: $("toast"),
    touchControls: $("touch-controls"),
    touchStick: $("touch-stick"),
    touchAim: $("touch-aim"),
    touchKnob: $("touch-knob"),
    touchAimKnob: $("touch-aim-knob"),
  };

  function detectTouch() {
    try {
      if ((navigator.maxTouchPoints || 0) > 0) return true;
      return Boolean(window.matchMedia && window.matchMedia("(pointer: coarse)").matches);
    } catch {
      return false;
    }
  }

  function safeGet(key) {
    if (window.GamesAccount) return window.GamesAccount.storageGet(key);
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function safeSet(key, value) {
    if (window.GamesAccount) { window.GamesAccount.storageSet(key, value); return; }
    try { localStorage.setItem(key, value); } catch {}
  }
  function safeRemove(key) {
    if (window.GamesAccount) { window.GamesAccount.storageRemove(key); return; }
    try { localStorage.removeItem(key); } catch {}
  }
  function accountName() {
    const account = window.GamesAccount;
    if (account && account.isLoggedIn()) return account.getUsername().trim().slice(0, 16);
    return "";
  }
  function randomToken() {
    try {
      const bytes = new Uint8Array(24);
      crypto.getRandomValues(bytes);
      return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    } catch {
      let token = "";
      for (let i = 0; i < 40; i += 1) token += Math.floor(Math.random() * 36).toString(36);
      return token;
    }
  }
  function getToken() {
    let token = safeGet("tanki_token");
    if (!token || !/^[A-Za-z0-9_-]{8,64}$/.test(token)) {
      token = randomToken();
      safeSet("tanki_token", token);
    }
    return token;
  }

  const state = {
    ws: null,
    wsOpen: false,
    connecting: false,
    intentionalLeave: false,
    reconnectTimer: null,
    reconnectAttempts: 0,
    token: getToken(),
    playerId: null,
    playerName: safeGet("tanki_name") || "",
    room: null,
    roomName: "",
    autoRoom: null,
    stateName: "home",
    screen: "home",
    rooms: [],
    lobby: null,
    match: null,
    result: null,
    controlMode: "mouse",
    targetKills: 7,
    maps: [],
    selectedMap: safeGet("tanki_map") || "classic",
    snapshots: [],
    latestSnapshot: null,
    renderClock: null,
    clockOffset: null,
    lastRenderAt: null,
    pendingEvents: [],
    renderTanks: new Map(),
    mapLayer: null,
    mapLayerKey: "",
    aimingCursor: false,
    effects: [],
    shakeUntil: 0,
    shakePower: 0,
    countdownValue: 0,
    lastFrame: performance.now(),
    lastInputSentAt: 0,
    lastHudAt: 0,
    ping: null,
    pingTimer: null,
    pingSeq: 0,
    toastTimer: null,
    bannerTimer: null,
    keys: new Set(),
    mouseDown: false,
    pointer: { x: 0, y: 0, inside: false },
    touchEnabled: detectTouch(),
    touch: {
      moveX: 0, moveY: 0, aimX: 0, aimY: 0, aimActive: false,
      resetMove: null, resetAim: null,
    },
    layout: null,
    view: { width: 1, height: 1, dpr: 1 },
    idleTime: 0,
    sound: safeGet("tanki_sound") !== "off",
    wasMyAlive: true,
  };

  // ------------------------------------------------------------------
  // Звук: WebAudio, без внешних файлов
  // ------------------------------------------------------------------
  const sfx = {
    ctx: null,
    ensure() {
      if (!state.sound) return;
      const Ctor = window.AudioContext || window.webkitAudioContext;
      if (!Ctor) return;
      if (!this.ctx) this.ctx = new Ctor();
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    },
    tone(freq, duration, type = "sine", volume = 0.03, slideTo = null, delay = 0) {
      if (!state.sound) return;
      this.ensure();
      if (!this.ctx) return;
      const now = this.ctx.currentTime + delay;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(Math.max(20, freq), now);
      if (slideTo) osc.frequency.exponentialRampToValueAtTime(Math.max(20, slideTo), now + duration);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(volume, now + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + duration + 0.03);
    },
    shoot() { this.tone(260, 0.12, "square", 0.028, 90); },
    brick() { this.tone(140, 0.08, "sawtooth", 0.018, 70); },
    spark() { this.tone(900, 0.05, "triangle", 0.012, 500); },
    shield() { this.tone(720, 0.12, "sine", 0.018, 1100); },
    explosion() {
      this.tone(120, 0.36, "sawtooth", 0.04, 38);
      this.tone(70, 0.3, "square", 0.025, 30, 0.03);
    },
    pickup() {
      this.tone(520, 0.08, "triangle", 0.022, 780);
      this.tone(780, 0.12, "triangle", 0.02, 1040, 0.07);
    },
    respawn() { this.tone(340, 0.12, "sine", 0.02, 640); },
    start() {
      this.tone(392, 0.12, "triangle", 0.022);
      this.tone(523, 0.14, "triangle", 0.022, null, 0.11);
      this.tone(784, 0.2, "triangle", 0.026, null, 0.23);
    },
    win() {
      [523, 659, 784, 1047].forEach((f, i) => this.tone(f, 0.2, "triangle", 0.025, null, i * 0.11));
    },
    lose() { this.tone(220, 0.28, "sine", 0.02, 110); },
    click() { this.tone(480, 0.04, "square", 0.008); },
  };

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function lerp(a, b, t) { return a + (b - a) * t; }
  function angleDelta(a, b) {
    let d = b - a;
    while (d > Math.PI) d -= Math.PI * 2;
    while (d < -Math.PI) d += Math.PI * 2;
    return d;
  }
  function hexToRgb(hex) {
    const value = (hex || "#ffffff").replace("#", "");
    const full = value.length === 3 ? value.split("").map((c) => c + c).join("") : value;
    const number = parseInt(full, 16);
    if (!Number.isFinite(number)) return { r: 255, g: 255, b: 255 };
    return { r: (number >> 16) & 255, g: (number >> 8) & 255, b: number & 255 };
  }
  function rgba(hex, alpha) {
    const { r, g, b } = hexToRgb(hex);
    return `rgba(${r},${g},${b},${alpha})`;
  }
  function mixColor(hex, target, amount) {
    const a = hexToRgb(hex);
    const b = hexToRgb(target);
    const t = clamp(amount, 0, 1);
    const r = Math.round(a.r + (b.r - a.r) * t);
    const g = Math.round(a.g + (b.g - a.g) * t);
    const bl = Math.round(a.b + (b.b - a.b) * t);
    return `rgb(${r},${g},${bl})`;
  }
  function lighten(hex, amount) { return mixColor(hex, "#ffffff", amount); }
  function darken(hex, amount) { return mixColor(hex, "#000000", amount); }

  function showHomeError(message) { dom.homeError.textContent = message || ""; }
  function toast(message) {
    dom.toast.textContent = message;
    dom.toast.classList.add("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => dom.toast.classList.remove("show"), 3000);
  }
  function showBanner(text, ms = 1500) {
    dom.battleBanner.textContent = text;
    dom.battleBanner.classList.remove("hidden");
    clearTimeout(state.bannerTimer);
    state.bannerTimer = setTimeout(() => dom.battleBanner.classList.add("hidden"), ms);
  }

  // ------------------------------------------------------------------
  // Сеть
  // ------------------------------------------------------------------
  function connectWS() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) return;
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = null;
    state.connecting = true;
    updateServerStatus();
    let socket;
    try {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${proto}://${location.host}${basePath()}ws`);
    } catch {
      state.connecting = false;
      scheduleReconnect();
      return;
    }
    state.ws = socket;
    socket.onopen = () => {
      state.wsOpen = true;
      state.connecting = false;
      state.reconnectAttempts = 0;
      updateServerStatus();
      updateButtons();
      startPing();
      const room = state.room || state.autoRoom;
      if (room) {
        showDisconnect(true);
        dom.disconnectText.textContent = "Возвращаемся в комнату…";
        send({ type: "join", room, name: state.playerName || getName(), token: state.token });
      } else {
        hideDisconnect();
      }
    };
    socket.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      if (message && typeof message === "object") handleMessage(message);
    };
    socket.onclose = () => {
      state.wsOpen = false;
      state.connecting = false;
      state.ws = null;
      stopPing();
      updateServerStatus();
      updateButtons();
      if (state.intentionalLeave) return;
      if (state.room || state.autoRoom) showDisconnect(true);
      scheduleReconnect();
    };
  }

  function scheduleReconnect() {
    if (state.reconnectTimer || state.intentionalLeave) return;
    const delay = Math.min(3000, 350 + state.reconnectAttempts * 300);
    state.reconnectAttempts += 1;
    state.reconnectTimer = setTimeout(() => {
      state.reconnectTimer = null;
      connectWS();
    }, delay);
  }

  function send(payload) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return false;
    try {
      const account = window.GamesAccount;
      if (account && account.isLoggedIn()) {
        payload = Object.assign({}, payload, { authToken: account.getAuthToken() });
      }
      state.ws.send(JSON.stringify(payload));
      return true;
    } catch {
      return false;
    }
  }

  function startPing() {
    stopPing();
    const ping = () => {
      if (!state.wsOpen) return;
      state.pingSeq += 1;
      send({ type: "ping", t: performance.now(), seq: state.pingSeq });
    };
    ping();
    state.pingTimer = setInterval(ping, 2000);
  }
  function stopPing() {
    if (state.pingTimer) clearInterval(state.pingTimer);
    state.pingTimer = null;
    state.ping = null;
    updatePing(null);
  }
  function updatePing(rtt) {
    const label = dom.pingPill.querySelector("b");
    dom.pingPill.classList.remove("warn", "bad");
    if (rtt == null) { label.textContent = "—"; return; }
    label.textContent = `${Math.round(rtt)} мс`;
    if (rtt > 140) dom.pingPill.classList.add("bad");
    else if (rtt > 70) dom.pingPill.classList.add("warn");
  }
  function updateServerStatus() {
    dom.serverDot.classList.remove("online", "offline");
    if (state.wsOpen) {
      dom.serverDot.classList.add("online");
      dom.serverStatus.textContent = state.room ? `Сервер онлайн · комната ${state.room}` : "Сервер онлайн · готов к игре";
    } else if (state.connecting) {
      dom.serverStatus.textContent = "Подключение к серверу…";
    } else {
      dom.serverDot.classList.add("offline");
      dom.serverStatus.textContent = "Нет связи с сервером — переподключаемся…";
    }
  }
  function updateButtons() {
    const open = state.wsOpen;
    dom.createBtn.disabled = !open;
    dom.joinBtn.disabled = !open;
    dom.readyBtn.disabled = !open;
    dom.resultReady.disabled = !open;
    renderRooms();
  }

  function getName() {
    const account = accountName();
    if (account) return account;
    const value = dom.nameInput.value.trim().slice(0, 16);
    return value || state.playerName || "Игрок";
  }
  function rememberName() {
    const name = getName();
    state.playerName = name;
    if (!accountName()) safeSet("tanki_name", name);
    return name;
  }
  function getRoomName() {
    return dom.roomNameInput.value.trim().slice(0, 24);
  }

  function createRoom() {
    sfx.ensure(); sfx.click(); showHomeError("");
    if (!state.wsOpen) { showHomeError("Сервер не подключён. Проверьте, что он запущен."); return; }
    send({
      type: "create",
      name: rememberName(),
      roomName: getRoomName(),
      controlMode: "mouse",
      mapId: state.selectedMap,
      token: state.token,
    });
  }
  function sendJoin(code) {
    if (!code) return;
    dom.roomInput.value = code;
    const name = rememberName();
    send({ type: "join", room: code, name, token: state.token });
  }
  function joinRoom() {
    sfx.ensure(); sfx.click(); showHomeError("");
    if (!state.wsOpen) { showHomeError("Сервер не подключён."); return; }
    const code = dom.roomInput.value.trim().toUpperCase();
    if (code.length !== 4) { showHomeError("Код комнаты состоит из 4 символов."); return; }
    sendJoin(code);
  }
  function joinRoomCode(code) {
    if (!code) return;
    sfx.ensure(); sfx.click(); showHomeError("");
    if (!state.wsOpen) { showHomeError("Сервер не подключён."); return; }
    sendJoin(code);
  }

  function handleMessage(message) {
    if (state.intentionalLeave && !["rooms", "pong", "left"].includes(message.type)) return;
    switch (message.type) {
      case "rooms": {
        state.rooms = Array.isArray(message.rooms) ? message.rooms : [];
        if (Array.isArray(message.maps) && message.maps.length) {
          state.maps = message.maps;
          ensureSelectedMap();
          renderHomeMaps();
          if (state.lobby) renderLobbyMaps();
        }
        renderRooms();
        break;
      }
      case "joined": onJoined(message); break;
      case "lobby": onLobby(message); break;
      case "match_start": onMatchStart(message); break;
      case "snapshot": onSnapshot(message); break;
      case "match_over": onMatchOver(message); break;
      case "waiting": toast(message.message || "Вы вступите в следующий матч."); break;
      case "pong": onPong(message); break;
      case "left": onLeft(); break;
      case "error": onError(message); break;
      default: break;
    }
  }

  function roomStateLabel(room) {
    if (room.state === "playing") return "Идёт бой";
    if (room.state === "countdown") return "Отсчёт";
    if (room.players >= room.maxPlayers) return "Полна";
    return "Войти";
  }
  function renderRooms() {
    if (!dom.roomsList) return;
    const rooms = state.rooms || [];
    dom.roomsCount.textContent = String(rooms.length);
    if (!rooms.length) {
      const empty = document.createElement("div");
      empty.className = "rooms-empty";
      empty.textContent = state.wsOpen ? "Пока нет открытых комнат — создайте первую." : "Ждём подключения к серверу…";
      dom.roomsList.replaceChildren(empty);
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const room of rooms) {
      const label = roomStateLabel(room);
      const item = document.createElement("button");
      item.type = "button";
      item.className = `room-item ${room.joinable ? "joinable" : "busy"}`;
      item.disabled = !room.joinable || !state.wsOpen;
      item.addEventListener("click", () => joinRoomCode(room.code));
      if (room.mapId) {
        const thumb = document.createElement("img");
        thumb.className = "room-map-thumb";
        thumb.src = `images/map-${room.mapId}.svg`;
        thumb.alt = "";
        thumb.width = 42;
        thumb.height = 27;
        thumb.draggable = false;
        item.appendChild(thumb);
      }
      const name = document.createElement("span");
      name.className = "room-item-name";
      name.textContent = room.name || "Арена";
      const meta = document.createElement("span");
      meta.className = "room-item-meta";
      const code = document.createElement("span");
      code.textContent = room.code;
      const players = document.createElement("span");
      players.textContent = `${room.players}/${room.maxPlayers}`;
      meta.append(code, players);
      if (room.mapName) {
        const map = document.createElement("span");
        map.textContent = room.mapName;
        map.title = "Карта боя";
        meta.append(map);
      }
      const status = document.createElement("span");
      status.className = "room-item-state";
      status.textContent = label;
      item.append(name, meta, status);
      fragment.appendChild(item);
    }
    dom.roomsList.replaceChildren(fragment);
  }

  function mapCatalog() {
    return Array.isArray(state.maps) ? state.maps : [];
  }
  function ensureSelectedMap() {
    const maps = mapCatalog();
    if (!maps.length) return;
    if (!maps.some((map) => map.id === state.selectedMap)) state.selectedMap = maps[0].id;
  }
  function mapDescription(mapId) {
    const map = mapCatalog().find((item) => item.id === mapId);
    return map ? (map.description || "") : "";
  }
  function mapNameFor(mapId) {
    const map = mapCatalog().find((item) => item.id === mapId);
    return map ? (map.name || map.id) : "";
  }
  function buildMapChips(container, activeId, disabled, onPick) {
    const fragment = document.createDocumentFragment();
    for (const map of mapCatalog()) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `map-chip ${map.id === activeId ? "active" : ""}`;
      btn.title = map.description || "";
      btn.disabled = disabled;
      btn.setAttribute("role", "radio");
      btn.setAttribute("aria-checked", map.id === activeId ? "true" : "false");
      const media = document.createElement("span");
      media.className = "map-thumb-wrap";
      const thumb = document.createElement("img");
      thumb.className = "map-thumb";
      thumb.src = `images/map-${map.id}.svg`;
      thumb.alt = "";
      thumb.draggable = false;
      media.appendChild(thumb);
      const label = document.createElement("span");
      label.className = "map-chip-label";
      label.textContent = map.name || map.id;
      btn.append(media, label);
      btn.addEventListener("click", () => onPick(map));
      fragment.appendChild(btn);
    }
    container.replaceChildren(fragment);
  }
  function renderHomeMaps() {
    const maps = mapCatalog();
    ensureSelectedMap();
    if (!maps.length) {
      dom.homeMaps.replaceChildren();
      dom.homeMapDesc.textContent = "Карты загрузятся после подключения к серверу.";
      return;
    }
    buildMapChips(dom.homeMaps, state.selectedMap, false, (map) => {
      state.selectedMap = map.id;
      safeSet("tanki_map", map.id);
      renderHomeMaps();
    });
    dom.homeMapDesc.textContent = mapDescription(state.selectedMap);
  }
  function renderLobbyMaps() {
    const lobby = state.lobby;
    const isHost = Boolean(lobby && lobby.you === lobby.hostId);
    const canEdit = Boolean(lobby && (lobby.state === "lobby" || lobby.state === "results"));
    const active = (lobby && lobby.mapId) || state.selectedMap;
    buildMapChips(dom.lobbyMaps, active, !isHost || !canEdit, (map) => {
      sfx.ensure(); sfx.click();
      send({ type: "set_map", mapId: map.id });
    });
    dom.lobbyMapDesc.textContent = mapDescription(active) || (mapCatalog().length ? "" : "Список карт недоступен.");
    if (!lobby) {
      dom.lobbyMapHint.textContent = "";
      return;
    }
    dom.lobbyMapHint.textContent = isHost
      ? (canEdit ? "Вы хост: карту можно сменить до старта матча." : "Карта зафиксирована на время матча.")
      : "Карту выбирает хост комнаты.";
  }

  function onJoined(message) {
    state.room = message.room;
    state.roomName = message.name || "";
    state.playerId = message.playerId;
    state.stateName = message.state || "lobby";
    state.autoRoom = null;
    safeSet("tanki_room", state.room);
    const url = new URL(location.href);
    url.searchParams.set("room", state.room);
    history.replaceState(null, "", url);
    hideDisconnect();
    showHomeError("");
    updateServerStatus();
    updateButtons();
  }

  function onLobby(message) {
    state.lobby = message;
    state.stateName = message.state;
    if (message.name) state.roomName = message.name;
    if (message.controlMode) state.controlMode = message.controlMode;
    if (message.targetKills) state.targetKills = message.targetKills;
    if (Array.isArray(message.maps) && message.maps.length) state.maps = message.maps;
    if (message.mapId) {
      state.selectedMap = message.mapId;
      safeSet("tanki_map", message.mapId);
      renderHomeMaps();
    }
    state.countdownValue = message.countdown || 0;
    const me = (message.players || []).find((p) => p.id === message.you);
    if (me) {
      state.playerId = me.id;
      state.playerName = me.name;
      safeSet("tanki_name", me.name);
    }
    if (message.state === "playing") {
      // Если у клиента ещё нет снимка (например, только что вошёл), покажем
      // игровой экран после первого snapshot.
      if (state.screen !== "game") {
        showScreen("game");
      }
      hideCountdown();
      updateHud(true);
      return;
    }
    if (message.state === "countdown") {
      renderLobby();
      showScreen("lobby");
      showCountdown(message.countdown || 0);
    } else if (message.state === "results") {
      hideCountdown();
      renderLobby();
      if (state.result) {
        renderResult();
        showScreen("result");
      } else if (state.screen === "home" || state.screen === "lobby") {
        showScreen("lobby");
      }
    } else {
      hideCountdown();
      renderLobby();
      if (state.screen !== "lobby" && state.screen !== "game") showScreen("lobby");
      else if (state.screen === "game") showScreen("lobby");
      else showScreen("lobby");
    }
    updateReadyButtons();
  }

  function showScreen(name) {
    state.screen = name;
    dom.screenHome.classList.toggle("hidden", name !== "home");
    dom.screenLobby.classList.toggle("hidden", name !== "lobby");
    dom.screenResult.classList.toggle("hidden", name !== "result");
    dom.hud.classList.toggle("hidden", name !== "game");
    if (dom.touchControls) {
      const showTouch = Boolean(state.touchEnabled && name === "game");
      dom.touchControls.classList.toggle("hidden", !showTouch);
    }
    if (name !== "game") resetTouchInput();
    if (name === "game") resizeCanvas();
    if (name === "game") updateHud(true);
  }

  function renderLobby() {
    const lobby = state.lobby;
    if (!lobby) return;
    const isHost = lobby.you === lobby.hostId;
    dom.lobbyName.textContent = lobby.name || "Арена";
    dom.lobbyCode.textContent = lobby.room;
    const canEdit = lobby.state === "lobby" || lobby.state === "results";
    dom.modeButtons.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === lobby.controlMode);
      btn.disabled = !isHost || !canEdit;
    });
    const touchNote = state.touchEnabled ? " На телефоне работают экранные джойстики." : "";
    dom.modeHint.textContent = (isHost
      ? (canEdit ? "Вы хост: можно переключить схему для всей комнаты." : "Схема зафиксирована на время матча.")
      : "Схему управления меняет хост комнаты.") + touchNote;
    renderLobbyMaps();

    const players = lobby.players || [];
    const fragment = document.createDocumentFragment();
    for (const player of players) {
      const card = document.createElement("div");
      card.className = `player-card ${player.ready ? "ready" : ""}`;
      const avatar = document.createElement("div");
      avatar.className = "player-avatar";
      avatar.style.background = player.color;
      avatar.textContent = (Array.from(player.name)[0] || "?").toUpperCase();
      const content = document.createElement("div");
      const name = document.createElement("div");
      name.className = "player-name";
      name.textContent = player.name + (player.id === lobby.hostId ? " · хост" : "");
      const meta = document.createElement("div");
      meta.className = "player-meta";
      meta.textContent = player.isBot ? "Бот · готов" : (player.ready ? "Готов" : "Не готов");
      content.append(name, meta);
      card.append(avatar, content);
      fragment.appendChild(card);
    }
    for (let i = players.length; i < 4; i += 1) {
      const empty = document.createElement("div");
      empty.className = "player-empty";
      empty.textContent = "Свободный слот";
      fragment.appendChild(empty);
    }
    dom.lobbyPlayers.replaceChildren(fragment);

    // Список ботов с кнопками удаления для хоста.
    const bots = players.filter((p) => p.isBot);
    const botsFrag = document.createDocumentFragment();
    for (const bot of bots) {
      const chip = document.createElement("span");
      chip.className = "bot-chip";
      const label = document.createElement("span");
      label.textContent = bot.name;
      chip.appendChild(label);
      if (isHost && canEdit) {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "×";
        remove.title = `Убрать ${bot.name}`;
        remove.setAttribute("aria-label", `Убрать ${bot.name}`);
        remove.addEventListener("click", () => send({ type: "remove_bot", botId: bot.id }));
        chip.appendChild(remove);
      }
      botsFrag.appendChild(chip);
    }
    dom.lobbyBots.replaceChildren(botsFrag);
    dom.addBot.disabled = !state.wsOpen || !isHost || !canEdit || players.length >= 4 || bots.length >= 3;
    dom.addBot.textContent = players.length >= 4 ? "Комната полна" : (bots.length >= 3 ? "Максимум 3 бота" : "Добавить бота");

    if (lobby.state === "countdown") {
      dom.lobbyHint.textContent = `Все готовы. Старт через ${lobby.countdown || 1}…`;
    } else if (lobby.state === "results") {
      dom.lobbyHint.textContent = "Матч завершён. Нажмите «Готов к реваншу», когда будете готовы.";
    } else if (players.length < 2) {
      dom.lobbyHint.textContent = "Нужно минимум 2 участника: позовите друга или добавьте бота.";
    } else if (players.some((p) => !p.ready && !p.isBot)) {
      dom.lobbyHint.textContent = "Ждём готовности всех людей.";
    } else {
      dom.lobbyHint.textContent = "Все готовы — начинаем!";
    }
    updateReadyButtons();
  }

  function updateReadyButtons() {
    const lobby = state.lobby;
    const me = lobby?.players?.find((p) => p.id === lobby.you);
    const ready = Boolean(me?.ready);
    dom.readyBtn.textContent = ready ? "Отменить готовность" : "Готов";
    if (lobby?.state === "countdown") dom.readyBtn.textContent = ready ? "Отменить готовность" : "Готов";
    dom.readyBtn.disabled = !state.wsOpen || !lobby || lobby.state === "playing";
    dom.resultReady.textContent = ready ? "Отменить готовность" : "Готов к реваншу";
    dom.resultReady.disabled = !state.wsOpen || !lobby || ready === undefined;
    if (lobby?.state === "results" && state.result) {
      const meRow = (state.result.standings || []).find((row) => row.id === lobby.you);
      if (meRow && ready) dom.resultReadyNote.textContent = "Вы готовы. Ждём остальных участников…";
      else if (meRow) dom.resultReadyNote.textContent = "Следующий матч начнётся, когда все будут готовы.";
    }
  }

  function toggleReady() {
    sfx.ensure(); sfx.click();
    const lobby = state.lobby;
    if (!lobby) return;
    const me = (lobby.players || []).find((p) => p.id === lobby.you);
    if (!me) return;
    send({ type: "ready", ready: !me.ready });
  }

  function copyRoomLink() {
    if (!state.lobby) return;
    const url = `${location.origin}${basePath()}?room=${state.lobby.room}`;
    const done = () => toast("Ссылка на комнату скопирована.");
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(url).then(done).catch(() => toast(url));
    else toast(url);
  }

  function leaveRoom() {
    sfx.click();
    state.intentionalLeave = true;
    send({ type: "leave" });
    cleanupAfterLeave();
  }
  function onLeft() {
    state.intentionalLeave = false;
    cleanupAfterLeave();
  }
  function cleanupAfterLeave() {
    state.room = null;
    state.autoRoom = null;
    state.stateName = "home";
    state.lobby = null;
    state.match = null;
    state.result = null;
    state.latestSnapshot = null;
    state.snapshots = [];
    state.renderClock = null;
    state.clockOffset = null;
    state.lastRenderAt = null;
    state.pendingEvents = [];
    state.renderTanks.clear();
    state.effects = [];
    state.keys.clear();
    state.mouseDown = false;
    safeRemove("tanki_room");
    const url = new URL(location.href);
    url.searchParams.delete("room");
    history.replaceState(null, "", url);
    hideCountdown();
    hideDisconnect();
    if (dom.killfeed) dom.killfeed.replaceChildren();
    showScreen("home");
    updateServerStatus();
    updateButtons();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) send({ type: "rooms" });
  }

  function onError(message) {
    const text = message.message || "Ошибка.";
    if (state.screen === "home") showHomeError(text);
    else toast(text);
  }
  function onPong(message) {
    const sentAt = typeof message.t === "number" ? message.t : Number(message.t);
    if (!Number.isFinite(sentAt)) return;
    const rtt = performance.now() - sentAt;
    if (rtt >= 0 && rtt < 5000) updatePing(rtt);
  }
  function hideDisconnect() { dom.disconnectOverlay.classList.add("hidden"); }
  function showDisconnect() {
    dom.disconnectOverlay.classList.remove("hidden");
    resizeCanvas();
  }

  function showCountdown(value) {
    state.countdownValue = value;
    dom.countdownOverlay.classList.remove("hidden");
    dom.countdownNumber.textContent = String(Math.max(1, value));
    if (state.touchEnabled) {
      dom.countdownNote.textContent = "Левый джойстик — движение, правый — прицел и огонь";
    } else {
      dom.countdownNote.textContent = state.controlMode === "classic"
        ? "Классика: WASD/стрелки — движение и поворот, пробел — выстрел"
        : "Мышь: WASD — движение, курсор — прицел, ЛКМ — выстрел";
    }
  }
  function hideCountdown() { dom.countdownOverlay.classList.add("hidden"); }

  // ------------------------------------------------------------------
  // Матч и снимки
  // ------------------------------------------------------------------
  function onMatchStart(message) {
    state.match = message;
    state.stateName = "playing";
    state.controlMode = message.controlMode || state.lobby?.controlMode || "mouse";
    state.targetKills = message.targetKills || 7;
    if (message.mapId) {
      state.selectedMap = message.mapId;
      safeSet("tanki_map", message.mapId);
      renderHomeMaps();
    }
    const playedMap = message.mapName || mapNameFor(message.mapId || state.selectedMap);
    state.result = null;
    state.latestSnapshot = null;
    state.snapshots = [];
    state.renderClock = null;
    state.clockOffset = null;
    state.lastRenderAt = null;
    state.pendingEvents = [];
    state.renderTanks.clear();
    state.effects = [];
    state.wasMyAlive = true;
    dom.killfeed.replaceChildren();
    dom.hudMatch.textContent = `МАТЧ ${message.match || 1}`;
    dom.hudMode.textContent = state.controlMode === "classic" ? "КЛАССИКА" : "МЫШЬ";
    if (dom.hudMap) dom.hudMap.textContent = (playedMap || "ПОЛИГОН").toUpperCase();
    dom.hudRoom.textContent = `КОМНАТА ${state.room || ""}`;
    hideCountdown();
    hideDisconnect();
    showScreen("game");
    showBanner(`МАТЧ ${message.match || 1}${playedMap ? ` · ${playedMap}` : ""}`);
    sfx.start();
    if (!(message.players || []).some((p) => p.id === state.playerId)) {
      showBanner("ВЫ ВСТУПИТЕ В СЛЕДУЮЩИЙ МАТЧ", 2400);
    }
  }

  function onSnapshot(message) {
    const now = performance.now();
    const time = Number(message.time);
    state.latestSnapshot = message;
    if (Number.isFinite(time)) {
      const snaps = state.snapshots;
      if (snaps.length && time <= snaps[snaps.length - 1].data.time) {
        // Защита от повторного или устаревшего снимка.
        const existing = snaps.findIndex((item) => item.data.time === time);
        if (existing !== -1) snaps[existing] = { data: message, recvAt: now };
        else {
          snaps.push({ data: message, recvAt: now });
          snaps.sort((a, b) => a.data.time - b.data.time);
        }
      } else {
        snaps.push({ data: message, recvAt: now });
      }
      while (snaps.length > 120) snaps.shift();
      if (state.clockOffset == null) {
        state.clockOffset = now / 1000 - time;
        state.renderClock = time - RENDER_DELAY;
      }
      if (Array.isArray(message.events) && message.events.length) {
        state.pendingEvents.push({
          due: now + RENDER_DELAY * 1000,
          events: message.events,
        });
      }
    }
    if (state.screen !== "game" && state.stateName === "playing") showScreen("game");
    if (message.mapName && dom.hudMap) {
      const label = String(message.mapName).toUpperCase();
      if (dom.hudMap.textContent !== label) dom.hudMap.textContent = label;
    }
    const me = (message.tanks || []).find((t) => t.id === state.playerId);
    if (me && me.alive) state.wasMyAlive = true;
  }

  function onMatchOver(message) {
    state.result = message;
    state.stateName = "results";
    state.keys.clear();
    state.mouseDown = false;
    hideCountdown();
    renderResult();
    showScreen("result");
    const won = message.winner && message.winner.id === state.playerId;
    if (won) sfx.win(); else sfx.lose();
  }

  function renderResult() {
    const result = state.result;
    if (!result) return;
    dom.resultKicker.textContent = `МАТЧ ${result.match || (state.match && state.match.match) || 1}`;
    const mapNote = result.mapName ? ` · карта «${result.mapName}»` : "";
    if (result.winner) {
      dom.resultTitle.textContent = `Победил ${result.winner.name}`;
      dom.resultSubtitle.textContent = `${result.winner.kills} фрагов · бой до ${result.targetKills} фрагов${mapNote}`;
      dom.resultTitle.style.color = result.winner.color;
    } else {
      dom.resultTitle.textContent = "Ничья";
      dom.resultSubtitle.textContent = `Бой до ${result.targetKills} фрагов${mapNote}`;
      dom.resultTitle.style.color = "";
    }
    const fragment = document.createDocumentFragment();
    (result.standings || []).forEach((row, index) => {
      const line = document.createElement("div");
      line.className = `result-row ${index === 0 ? "first" : ""}`;
      const dot = document.createElement("span");
      dot.className = "score-dot";
      dot.style.background = row.color;
      const name = document.createElement("span");
      name.className = "result-name";
      name.textContent = row.name + (row.id === state.playerId ? " (вы)" : "");
      const stats = document.createElement("span");
      stats.className = "result-stat";
      stats.textContent = `${row.kills} фрагов · ${row.deaths} смертей`;
      line.append(dot, name, stats);
      fragment.appendChild(line);
    });
    dom.resultTable.replaceChildren(fragment);
    updateReadyButtons();
  }

  // ------------------------------------------------------------------
  // Ввод
  // ------------------------------------------------------------------
  const KEY_ALIASES = {
    up: ["KeyW", "ArrowUp"],
    down: ["KeyS", "ArrowDown"],
    left: ["KeyA", "ArrowLeft"],
    right: ["KeyD", "ArrowRight"],
    fire: ["Space"],
  };
  function isGameActive() {
    return state.screen === "game" && state.stateName === "playing" && state.wsOpen;
  }

  function onKeyDown(event) {
    if (!isGameActive()) return;
    const code = event.code;
    const blocked = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space"];
    if (blocked.includes(code)) event.preventDefault();
    if (code === "Space") {
      sfx.ensure();
      state.keys.add("fire");
      if (!event.repeat) sendInput(performance.now(), true);
      return;
    }
    for (const [action, codes] of Object.entries(KEY_ALIASES)) {
      if (codes.includes(code)) state.keys.add(action);
    }
    if (!event.repeat) sendInput(performance.now(), true);
  }
  function onKeyUp(event) {
    const code = event.code;
    if (code === "Space") { state.keys.delete("fire"); sendInput(performance.now(), true); return; }
    for (const [action, codes] of Object.entries(KEY_ALIASES)) {
      if (codes.includes(code)) state.keys.delete(action);
    }
    sendInput(performance.now(), true);
  }

  function worldFromScreen(clientX, clientY) {
    const layout = state.layout;
    if (!layout) return { x: GRID_W / 2, y: GRID_H / 2 };
    return {
      x: (clientX - layout.ox) / layout.cell,
      y: (clientY - layout.oy) / layout.cell,
    };
  }

  function updatePointer(event) {
    const rect = dom.canvas.getBoundingClientRect();
    state.pointer.x = event.clientX - rect.left;
    state.pointer.y = event.clientY - rect.top;
    state.pointer.inside = true;
  }

  function sendInput(now, force = false) {
    if (!isGameActive()) return;
    if (!force && now - state.lastInputSentAt < 33) return;
    state.lastInputSentAt = now;
    const keys = state.keys;
    const active = ["up", "down", "left", "right"].some((k) => keys.has(k));
    let fire = keys.has("fire");
    if (state.controlMode === "mouse") fire = fire || state.mouseDown;
    if (!active && !fire && !force && state._lastSentIdle) return;
    state._lastSentIdle = !active && !fire;
    const world = worldFromScreen(state.pointer.x, state.pointer.y);
    send({
      type: "input",
      input: {
        up: keys.has("up"),
        down: keys.has("down"),
        left: keys.has("left"),
        right: keys.has("right"),
        fire,
        aim_x: world.x,
        aim_y: world.y,
      },
    });
  }

  // ------------------------------------------------------------------
  // Сенсорное управление: левый джойстик — движение, правый — прицел и огонь
  // ------------------------------------------------------------------
  function updateTouchMove(x, y) {
    const t = state.touch;
    t.moveX = x;
    t.moveY = y;
    for (const action of ["up", "down", "left", "right"]) state.keys.delete(action);
    if (x < -0.32) state.keys.add("left");
    if (x > 0.32) state.keys.add("right");
    if (y < -0.32) state.keys.add("up");
    if (y > 0.32) state.keys.add("down");
    if (isGameActive()) sendInput(performance.now(), true);
  }

  function updateTouchAimPointer() {
    if (!state.layout) return;
    const own = state.renderTanks.get(state.playerId) ||
      (state.latestSnapshot?.tanks || []).find((tank) => tank.id === state.playerId);
    const wx = own ? own.x : GRID_W / 2;
    const wy = own ? own.y : GRID_H / 2;
    const sx = state.layout.ox + wx * state.layout.cell;
    const sy = state.layout.oy + wy * state.layout.cell;
    const t = state.touch;
    const len = Math.hypot(t.aimX, t.aimY);
    const ax = len > 0.01 ? t.aimX / len : 0;
    const ay = len > 0.01 ? t.aimY / len : -1;
    state.pointer.x = sx + ax * 1600;
    state.pointer.y = sy + ay * 1600;
    state.pointer.inside = true;
  }

  function updateTouchAim(x, y) {
    const t = state.touch;
    if (Math.abs(x) > 0.03 || Math.abs(y) > 0.03) {
      t.aimX = x;
      t.aimY = y;
    }
    t.aimActive = true;
    state.keys.add("fire");
    updateTouchAimPointer();
    if (isGameActive()) sendInput(performance.now(), true);
  }

  function finishTouchAim() {
    state.touch.aimActive = false;
    state.keys.delete("fire");
    if (isGameActive()) sendInput(performance.now(), true);
  }

  function resetTouchInput() {
    const t = state.touch;
    if (t.resetMove) t.resetMove();
    if (t.resetAim) t.resetAim();
    t.moveX = 0;
    t.moveY = 0;
    t.aimActive = false;
  }

  function setupTouchControls() {
    if (!state.touchEnabled || !dom.touchStick || !dom.touchAim) return;
    document.body.classList.add("touch-ui");
    const bind = (el, knob, onMove, onEnd) => {
      const base = el.querySelector(".touch-base");
      let pointerId = null;
      const reset = () => {
        if (pointerId !== null) {
          try { el.releasePointerCapture(pointerId); } catch { /* захват уже снят */ }
          pointerId = null;
        }
        el.classList.remove("active");
        knob.style.transform = "translate(-50%, -50%)";
        onEnd();
      };
      const update = (event) => {
        const rect = base.getBoundingClientRect();
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        let dx = event.clientX - cx;
        let dy = event.clientY - cy;
        const max = rect.width * 0.34;
        const len = Math.hypot(dx, dy);
        if (len > max && len > 0) { dx = dx / len * max; dy = dy / len * max; }
        knob.style.transform = `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`;
        const norm = max > 0 ? 1 / max : 0;
        onMove(dx * norm, dy * norm);
      };
      el.addEventListener("pointerdown", (event) => {
        if (pointerId !== null) return;
        pointerId = event.pointerId;
        try { el.setPointerCapture(pointerId); } catch { /* не критично */ }
        el.classList.add("active");
        sfx.ensure();
        update(event);
        event.preventDefault();
      });
      el.addEventListener("pointermove", (event) => {
        if (pointerId !== event.pointerId) return;
        update(event);
        event.preventDefault();
      });
      const end = (event) => {
        if (pointerId === null || event.pointerId !== pointerId) return;
        reset();
        event.preventDefault();
      };
      el.addEventListener("pointerup", end);
      el.addEventListener("pointercancel", end);
      return reset;
    };
    state.touch.resetMove = bind(dom.touchStick, dom.touchKnob, updateTouchMove, () => updateTouchMove(0, 0));
    state.touch.resetAim = bind(dom.touchAim, dom.touchAimKnob, updateTouchAim, finishTouchAim);
  }

  // ------------------------------------------------------------------
  // События и эффекты
  // ------------------------------------------------------------------
  function processEvents(events) {
    const now = performance.now();
    for (const event of events) {
      if (!event || typeof event !== "object") continue;
      switch (event.type) {
        case "fire": {
          sfx.shoot();
          const color = event.color || "#ffd27f";
          const angle = Number(event.angle) || 0;
          state.effects.push({ kind: "muzzle", x: event.x, y: event.y, angle, color, start: now, duration: 130 });
          break;
        }
        case "brick": {
          sfx.brick();
          spawnBurst(event.x, event.y, "#c97745", 6, 0.7, now);
          break;
        }
        case "spark": {
          sfx.spark();
          spawnBurst(event.x, event.y, "#ffe7a3", 4, 0.5, now);
          break;
        }
        case "shield": {
          sfx.shield();
          state.effects.push({ kind: "ring", x: event.x, y: event.y, color: event.color || "#63d7ff", start: now, duration: 260 });
          break;
        }
        case "explosion": {
          sfx.explosion();
          state.shakeUntil = now + 360;
          state.shakePower = 0.15;
          spawnBurst(event.x, event.y, event.color || "#ff9f43", 22, 2.2, now);
          spawnBurst(event.x, event.y, "#ffe7a3", 10, 1.5, now);
          state.effects.push({ kind: "explosion", x: event.x, y: event.y, color: event.color || "#ff9f43", start: now, duration: 380 });
          if (event.id === state.playerId) state.wasMyAlive = false;
          if (event.killer && event.by && event.by !== event.id) {
            const tanks = state.latestSnapshot?.tanks || [];
            const victim = tanks.find((tank) => tank.id === event.id);
            const killer = tanks.find((tank) => tank.id === event.by);
            addKillFeed(event.killer, victim?.name || "Танк", killer?.color || event.color);
          }
          break;
        }
        case "powerup": {
          sfx.pickup();
          state.effects.push({ kind: "ring", x: event.x, y: event.y, color: powerupColor(event.kind), start: now, duration: 350 });
          spawnBurst(event.x, event.y, powerupColor(event.kind), 10, 1.2, now);
          break;
        }
        case "powerup_spawn": {
          state.effects.push({ kind: "ring", x: event.x, y: event.y, color: powerupColor(event.kind), start: now, duration: 300 });
          break;
        }
        case "respawn": {
          if (event.id === state.playerId) sfx.respawn();
          state.effects.push({ kind: "ring", x: event.x, y: event.y, color: event.color || "#63d7ff", start: now, duration: 320 });
          break;
        }
        case "leave": {
          spawnBurst(event.x, event.y, "#9fb3c8", 8, 1.0, now);
          break;
        }
        default: break;
      }
    }
  }

  function spawnBurst(x, y, color, count, power, start) {
    const parts = [];
    for (let i = 0; i < count; i += 1) {
      const angle = Math.random() * Math.PI * 2;
      const speed = (0.35 + Math.random() * 0.9) * power;
      parts.push({
        dx: Math.cos(angle) * speed,
        dy: Math.sin(angle) * speed,
        size: 0.05 + Math.random() * 0.11,
      });
    }
    if (state.effects.length > 260) state.effects.splice(0, 60);
    state.effects.push({ kind: "burst", x, y, color, parts, start, duration: 460 + Math.random() * 220 });
  }

  function powerupColor(kind) {
    return { shield: "#63d7ff", speed: "#a7ff5e", rapid: "#ffb84d", triple: "#ff6ea8" }[kind] || "#ffffff";
  }
  function powerupLetter(kind) {
    return { shield: "З", speed: "С", rapid: "Р", triple: "Т" }[kind] || "?";
  }

  function addKillFeed(killer, victim, color) {
    if (!dom.killfeed || !killer || !victim) return;
    const item = document.createElement("div");
    item.className = "kill-item";
    const from = document.createElement("span");
    from.className = "kill-killer";
    from.textContent = killer;
    from.style.color = color || "#ffb454";
    const arrow = document.createElement("span");
    arrow.className = "kill-arrow";
    arrow.textContent = "→";
    const to = document.createElement("span");
    to.className = "kill-victim";
    to.textContent = victim;
    item.append(from, arrow, to);
    dom.killfeed.prepend(item);
    while (dom.killfeed.children.length > 4) dom.killfeed.lastElementChild.remove();
    requestAnimationFrame(() => item.classList.add("show"));
    setTimeout(() => {
      item.classList.remove("show");
      setTimeout(() => item.remove(), 240);
    }, 3800);
  }

  // ------------------------------------------------------------------
  // Отрисовка
  // ------------------------------------------------------------------
  function resizeCanvas() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(1, window.innerWidth);
    const height = Math.max(1, window.innerHeight);
    dom.canvas.width = Math.round(width * dpr);
    dom.canvas.height = Math.round(height * dpr);
    dom.canvas.style.width = `${width}px`;
    dom.canvas.style.height = `${height}px`;
    state.view = { width, height, dpr };
  }

  function computeLayout() {
    const view = state.view;
    const isGame = state.screen === "game" || state.screen === "result";
    const top = isGame ? (view.width < 640 ? 64 : 76) : 18;
    const left = isGame && view.width >= 1000 ? 180 : 12;
    const right = 12;
    const bottom = 18;
    const availableW = Math.max(120, view.width - left - right);
    const availableH = Math.max(120, view.height - top - bottom);
    const cell = Math.max(4, Math.min(availableW / GRID_W, availableH / GRID_H));
    return {
      width: view.width,
      height: view.height,
      cell,
      ox: left + (availableW - GRID_W * cell) / 2,
      oy: top + (availableH - GRID_H * cell) / 2,
    };
  }

  function px(layout, x, y) {
    return [layout.ox + x * layout.cell, layout.oy + y * layout.cell];
  }

  function roundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }

  function drawBackdrop(ctx, layout) {
    const w = layout.width, h = layout.height;
    const base = ctx.createLinearGradient(0, 0, w, h);
    base.addColorStop(0, "#07111d");
    base.addColorStop(0.48, "#050c15");
    base.addColorStop(1, "#03070d");
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, w, h);

    const cyan = ctx.createRadialGradient(w * 0.12, h * 0.02, 0, w * 0.12, h * 0.02, Math.max(w, h) * 0.75);
    cyan.addColorStop(0, "rgba(95,214,255,0.13)");
    cyan.addColorStop(0.55, "rgba(95,214,255,0.035)");
    cyan.addColorStop(1, "rgba(95,214,255,0)");
    ctx.fillStyle = cyan;
    ctx.fillRect(0, 0, w, h);

    const amber = ctx.createRadialGradient(w * 0.96, h * 1.04, 0, w * 0.96, h * 1.04, Math.max(w, h) * 0.7);
    amber.addColorStop(0, "rgba(255,180,84,0.11)");
    amber.addColorStop(0.5, "rgba(255,180,84,0.025)");
    amber.addColorStop(1, "rgba(255,180,84,0)");
    ctx.fillStyle = amber;
    ctx.fillRect(0, 0, w, h);

    ctx.save();
    ctx.strokeStyle = "rgba(126,190,235,0.032)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    const step = 58;
    for (let x = -h; x < w + h; x += step) {
      ctx.moveTo(x, 0);
      ctx.lineTo(x + h * 0.32, h);
    }
    for (let y = 0; y < h; y += step) {
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
    }
    ctx.stroke();
    ctx.restore();

    const vignette = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.28, w / 2, h / 2, Math.max(w, h) * 0.72);
    vignette.addColorStop(0, "rgba(0,0,0,0)");
    vignette.addColorStop(0.72, "rgba(0,0,0,0.18)");
    vignette.addColorStop(1, "rgba(0,0,0,0.55)");
    ctx.fillStyle = vignette;
    ctx.fillRect(0, 0, w, h);
  }

  function drawIdle(ctx, layout) {
    const cell = layout.cell;
    const x = layout.ox, y = layout.oy;
    const w = GRID_W * cell, h = GRID_H * cell;
    const radius = Math.min(26, cell * 0.9);
    ctx.save();

    ctx.shadowColor = "rgba(95,214,255,0.22)";
    ctx.shadowBlur = cell * 2.2;
    const base = ctx.createLinearGradient(x, y, x + w, y + h);
    base.addColorStop(0, "rgba(12,30,48,0.92)");
    base.addColorStop(0.55, "rgba(6,16,28,0.9)");
    base.addColorStop(1, "rgba(4,10,18,0.94)");
    ctx.fillStyle = base;
    roundRect(ctx, x, y, w, h, radius);
    ctx.fill();
    ctx.shadowBlur = 0;

    ctx.save();
    roundRect(ctx, x, y, w, h, radius);
    ctx.clip();

    ctx.strokeStyle = "rgba(126,190,235,0.08)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 1; i < GRID_W; i += 1) {
      ctx.moveTo(x + i * cell, y);
      ctx.lineTo(x + i * cell, y + h);
    }
    for (let j = 1; j < GRID_H; j += 1) {
      ctx.moveTo(x, y + j * cell);
      ctx.lineTo(x + w, y + j * cell);
    }
    ctx.stroke();

    const cx = x + w / 2, cy = y + h / 2;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = "rgba(95,214,255,0.16)";
    for (let i = 0; i < 4; i += 1) {
      ctx.lineWidth = i === 0 ? 1.4 : 1;
      ctx.beginPath();
      ctx.arc(0, 0, cell * (1.4 + i * 1.55) + Math.sin(state.idleTime * 0.8 + i) * cell * 0.08, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.rotate(state.idleTime * 0.18);
    ctx.strokeStyle = "rgba(255,180,84,0.38)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(0, 0, cell * 3.4, -0.25, 0.85);
    ctx.stroke();
    ctx.rotate(Math.PI);
    ctx.strokeStyle = "rgba(95,214,255,0.4)";
    ctx.beginPath();
    ctx.arc(0, 0, cell * 4.5, -0.15, 0.7);
    ctx.stroke();
    ctx.restore();

    ctx.translate(cx, cy);
    ctx.rotate(state.idleTime * 0.35);
    ctx.strokeStyle = "rgba(255,180,84,0.55)";
    ctx.lineWidth = Math.max(1.5, cell * 0.06);
    const d = cell * 0.62;
    ctx.beginPath();
    ctx.moveTo(0, -d); ctx.lineTo(d, 0); ctx.lineTo(0, d); ctx.lineTo(-d, 0); ctx.closePath();
    ctx.stroke();
    ctx.restore();

    ctx.strokeStyle = "rgba(95,214,255,0.28)";
    ctx.lineWidth = 1.2;
    roundRect(ctx, x + 0.5, y + 0.5, w - 1, h - 1, radius);
    ctx.stroke();
    ctx.restore();
  }

  function updateRenderClock(now) {
    const snaps = state.snapshots;
    if (!snaps.length) return null;
    const newest = snaps[snaps.length - 1];
    const dt = state.lastRenderAt == null
      ? 0.001
      : Math.min(0.05, Math.max(0.001, (now - state.lastRenderAt) / 1000));
    state.lastRenderAt = now;
    const sample = newest.recvAt / 1000 - newest.data.time;
    if (state.clockOffset == null) {
      state.clockOffset = sample;
      state.renderClock = newest.data.time - RENDER_DELAY;
    } else if (sample < state.clockOffset) {
      // Минимальная задержка — самый свежий снимок; всплески сети не должны
      // отбрасывать время отрисовки назад.
      state.clockOffset = sample;
    } else {
      state.clockOffset += (sample - state.clockOffset) * Math.min(1, dt * 0.35);
    }
    if (state.renderClock == null) state.renderClock = newest.data.time - RENDER_DELAY;
    const target = now / 1000 - state.clockOffset - RENDER_DELAY;
    let next = state.renderClock + dt;
    const diff = target - next;
    if (diff > 0) next += Math.min(diff, dt * 1.2);
    else next += Math.max(diff, -dt * 0.5);
    // Не убегаем дальше одного короткого шага предсказания.
    const maxClock = newest.data.time + MAX_EXTRAPOLATION;
    if (next > maxClock) next = Math.max(state.renderClock, maxClock);
    if (next < state.renderClock) next = state.renderClock;
    state.renderClock = next;
    while (snaps.length > 2 && snaps[1].data.time < next - 0.5) snaps.shift();
    return next;
  }

  function sampleSnapshots(t) {
    const snaps = state.snapshots;
    if (!snaps.length) return null;
    const first = snaps[0].data;
    const last = snaps[snaps.length - 1].data;
    if (t <= first.time) return { a: first, b: first, t: 0, renderTime: t };
    if (t >= last.time) {
      const prev = snaps.length > 1 ? snaps[snaps.length - 2].data : last;
      const span = Math.max(1 / 120, last.time - prev.time);
      const over = Math.min(MAX_EXTRAPOLATION, t - last.time);
      return { a: prev, b: last, t: 1 + over / span, renderTime: t };
    }
    let index = snaps.length - 1;
    while (index > 0 && snaps[index].data.time > t) index -= 1;
    const a = snaps[index].data;
    const b = (snaps[index + 1] || snaps[index]).data;
    const span = Math.max(1 / 120, b.time - a.time);
    return { a, b, t: clamp((t - a.time) / span, 0, 1), renderTime: t };
  }

  function getRenderPair(now) {
    const clock = updateRenderClock(now);
    if (clock == null) return null;
    return sampleSnapshots(clock);
  }

  function mapLayerKey(map, layout) {
    return `${layout.cell.toFixed(2)}|${state.view.dpr || 1}|${(map || []).join("")}`;
  }

  function drawArenaFloor(ctx, layout) {
    const cell = layout.cell;
    const w = GRID_W * cell, h = GRID_H * cell;
    const base = ctx.createLinearGradient(0, 0, w, h);
    base.addColorStop(0, "#0c1f31");
    base.addColorStop(0.42, "#081725");
    base.addColorStop(1, "#050e19");
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, w, h);

    const center = ctx.createRadialGradient(w * 0.5, h * 0.45, 0, w * 0.5, h * 0.45, Math.max(w, h) * 0.66);
    center.addColorStop(0, "rgba(95,214,255,0.075)");
    center.addColorStop(0.55, "rgba(95,214,255,0.018)");
    center.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = center;
    ctx.fillRect(0, 0, w, h);

    for (let y = 0; y < GRID_H; y += 1) {
      for (let x = 0; x < GRID_W; x += 1) {
        if ((x + y) % 2 === 0) continue;
        ctx.fillStyle = "rgba(255,255,255,0.012)";
        ctx.fillRect(x * cell, y * cell, cell, cell);
      }
    }

    ctx.strokeStyle = "rgba(126,190,235,0.075)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 1; i < GRID_W; i += 1) {
      ctx.moveTo(i * cell, 0);
      ctx.lineTo(i * cell, h);
    }
    for (let j = 1; j < GRID_H; j += 1) {
      ctx.moveTo(0, j * cell);
      ctx.lineTo(w, j * cell);
    }
    ctx.stroke();

    ctx.fillStyle = "rgba(95,214,255,0.09)";
    for (let y = 3; y < GRID_H; y += 4) {
      for (let x = 2; x < GRID_W; x += 4) {
        const dot = Math.max(1, cell * 0.035);
        ctx.fillRect(x * cell + cell / 2 - dot / 2, y * cell + cell / 2 - dot / 2, dot, dot);
      }
    }

    const shade = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.25, w / 2, h / 2, Math.max(w, h) * 0.72);
    shade.addColorStop(0, "rgba(0,0,0,0)");
    shade.addColorStop(1, "rgba(0,0,0,0.32)");
    ctx.fillStyle = shade;
    ctx.fillRect(0, 0, w, h);
  }

  function drawBrickTile(ctx, px0, py0, cell, x, y) {
    const pad = Math.max(1, cell * 0.045);
    ctx.fillStyle = "rgba(0,0,0,0.36)";
    roundRect(ctx, px0 + pad, py0 + pad * 1.5, cell - pad * 2, cell - pad * 2, cell * 0.09);
    ctx.fill();

    const base = ctx.createLinearGradient(px0, py0, px0, py0 + cell);
    base.addColorStop(0, "#59331f");
    base.addColorStop(1, "#2a160f");
    ctx.fillStyle = base;
    roundRect(ctx, px0 + pad, py0 + pad, cell - pad * 2, cell - pad * 2, cell * 0.085);
    ctx.fill();

    ctx.save();
    roundRect(ctx, px0 + pad * 1.3, py0 + pad * 1.3, cell - pad * 2.6, cell - pad * 2.6, cell * 0.07);
    ctx.clip();
    const gap = Math.max(1, cell * 0.028);
    const bw = (cell - gap * 3) / 2;
    const bh = (cell - gap * 4) / 3;
    for (let row = 0; row < 3; row += 1) {
      const offset = row % 2 ? -(bw + gap) / 2 : 0;
      for (let col = -1; col < 3; col += 1) {
        const bx = px0 + gap + col * (bw + gap) + offset;
        const by = py0 + gap + row * (bh + gap);
        const tone = (row + col + x + y + 6) % 3;
        ctx.fillStyle = tone === 0 ? "#d07838" : tone === 1 ? "#bd612d" : "#e08a45";
        roundRect(ctx, bx, by, bw, bh, Math.max(1, cell * 0.022));
        ctx.fill();
        ctx.fillStyle = "rgba(255,218,176,0.2)";
        ctx.fillRect(bx + Math.max(1, cell * 0.018), by + Math.max(1, cell * 0.014), bw - cell * 0.036, Math.max(1, bh * 0.2));
        ctx.fillStyle = "rgba(40,12,4,0.24)";
        ctx.fillRect(bx + Math.max(1, cell * 0.018), by + bh - Math.max(1, bh * 0.18), bw - cell * 0.036, Math.max(1, bh * 0.16));
      }
    }
    ctx.restore();

    ctx.strokeStyle = "rgba(255,190,140,0.24)";
    ctx.lineWidth = Math.max(1, cell * 0.022);
    ctx.beginPath();
    ctx.moveTo(px0 + pad * 1.7, py0 + pad * 1.25);
    ctx.lineTo(px0 + cell - pad * 1.7, py0 + pad * 1.25);
    ctx.stroke();
    ctx.strokeStyle = "rgba(18,7,3,0.55)";
    ctx.lineWidth = Math.max(1, cell * 0.025);
    roundRect(ctx, px0 + pad, py0 + pad, cell - pad * 2, cell - pad * 2, cell * 0.085);
    ctx.stroke();
  }

  function drawSteelTile(ctx, px0, py0, cell, x, y, border) {
    const pad = Math.max(1, cell * 0.035);
    ctx.fillStyle = "rgba(0,0,0,0.42)";
    roundRect(ctx, px0 + pad * 1.15, py0 + pad * 1.55, cell - pad * 2.3, cell - pad * 2.2, cell * 0.11);
    ctx.fill();

    const metal = ctx.createLinearGradient(px0, py0, px0 + cell * 0.35, py0 + cell);
    metal.addColorStop(0, "#a6bdd2");
    metal.addColorStop(0.34, "#667f96");
    metal.addColorStop(0.7, "#425668");
    metal.addColorStop(1, "#2b3a49");
    ctx.fillStyle = metal;
    roundRect(ctx, px0 + pad, py0 + pad, cell - pad * 2, cell - pad * 2, cell * 0.1);
    ctx.fill();
    ctx.strokeStyle = "rgba(6,14,23,0.68)";
    ctx.lineWidth = Math.max(1, cell * 0.03);
    roundRect(ctx, px0 + pad, py0 + pad, cell - pad * 2, cell - pad * 2, cell * 0.1);
    ctx.stroke();

    ctx.fillStyle = "rgba(255,255,255,0.055)";
    roundRect(ctx, px0 + pad * 2.1, py0 + pad * 2.1, cell - pad * 4.2, cell - pad * 4.2, cell * 0.06);
    ctx.fill();

    ctx.strokeStyle = "rgba(223,244,255,0.38)";
    ctx.lineWidth = Math.max(1, cell * 0.025);
    ctx.beginPath();
    ctx.moveTo(px0 + pad * 1.8, py0 + pad * 1.8);
    ctx.lineTo(px0 + cell - pad * 1.8, py0 + pad * 1.8);
    ctx.lineTo(px0 + cell - pad * 1.8, py0 + cell * 0.42);
    ctx.stroke();

    ctx.strokeStyle = "rgba(0,0,0,0.38)";
    ctx.beginPath();
    ctx.moveTo(px0 + pad * 1.8, py0 + cell - pad * 1.8);
    ctx.lineTo(px0 + cell - pad * 1.8, py0 + cell - pad * 1.8);
    ctx.lineTo(px0 + cell - pad * 1.8, py0 + cell * 0.62);
    ctx.stroke();

    const rivet = Math.max(1, cell * 0.035);
    for (const rx of [0.24, 0.76]) {
      for (const ry of [0.24, 0.76]) {
        const cx = px0 + cell * rx, cy = py0 + cell * ry;
        ctx.fillStyle = "rgba(5,12,20,0.7)";
        ctx.beginPath();
        ctx.arc(cx, cy, rivet, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "rgba(218,240,255,0.28)";
        ctx.beginPath();
        ctx.arc(cx - rivet * 0.28, cy - rivet * 0.28, rivet * 0.38, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    if (border) {
      ctx.strokeStyle = "rgba(95,214,255,0.12)";
      ctx.lineWidth = Math.max(1, cell * 0.025);
      roundRect(ctx, px0 + pad * 1.5, py0 + pad * 1.5, cell - pad * 3, cell - pad * 3, cell * 0.07);
      ctx.stroke();
    }
  }

  function buildMapLayer(map, layout) {
    const cell = layout.cell;
    const dpr = state.view.dpr || 1;
    const w = GRID_W * cell, h = GRID_H * cell;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(w * dpr));
    canvas.height = Math.max(1, Math.round(h * dpr));
    const layer = canvas.getContext("2d");
    layer.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawArenaFloor(layer, layout);
    for (let y = 0; y < GRID_H; y += 1) {
      const row = map[y] || "";
      for (let x = 0; x < GRID_W; x += 1) {
        const ch = row[x] || ".";
        const px0 = x * cell, py0 = y * cell;
        if (ch === "B") drawBrickTile(layer, px0, py0, cell, x, y);
        else if (ch === "#") drawSteelTile(layer, px0, py0, cell, x, y, x === 0 || y === 0 || x === GRID_W - 1 || y === GRID_H - 1);
      }
    }
    return canvas;
  }

  function drawMapLayer(ctx, layout, map) {
    const key = mapLayerKey(map, layout);
    if (!state.mapLayer || state.mapLayerKey !== key) {
      state.mapLayer = buildMapLayer(map, layout);
      state.mapLayerKey = key;
    }
    const cell = layout.cell;
    ctx.drawImage(state.mapLayer, layout.ox, layout.oy, GRID_W * cell, GRID_H * cell);
  }

  function drawWater(ctx, layout, map, now) {
    const cell = layout.cell;
    const cells = [];
    for (let y = 0; y < GRID_H; y += 1) {
      const row = map[y] || "";
      for (let x = 0; x < GRID_W; x += 1) {
        if (row[x] === "~") cells.push([x, y]);
      }
    }
    if (!cells.length) return;

    for (const [x, y] of cells) {
      const px0 = layout.ox + x * cell, py0 = layout.oy + y * cell;
      const base = ctx.createLinearGradient(px0, py0, px0, py0 + cell);
      base.addColorStop(0, "#0d3a59");
      base.addColorStop(0.55, "#0a2c47");
      base.addColorStop(1, "#061c30");
      ctx.fillStyle = base;
      ctx.fillRect(px0, py0, cell, cell);
      ctx.fillStyle = "rgba(95,214,255,0.055)";
      ctx.fillRect(px0, py0, cell, cell * 0.45);
    }

    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    ctx.strokeStyle = "rgba(122,231,255,0.36)";
    ctx.lineWidth = Math.max(1, cell * 0.034);
    ctx.lineCap = "round";
    ctx.beginPath();
    for (const [x, y] of cells) {
      const px0 = layout.ox + x * cell, py0 = layout.oy + y * cell;
      for (let k = 0; k < 3; k += 1) {
        const wy = py0 + cell * (0.26 + k * 0.24) + Math.sin(now / 760 + x * 1.05 + y * 0.72 + k * 1.7) * cell * 0.055;
        ctx.moveTo(px0 + cell * 0.1, wy);
        ctx.bezierCurveTo(px0 + cell * 0.3, wy - cell * 0.1, px0 + cell * 0.56, wy + cell * 0.1, px0 + cell * 0.9, wy);
      }
    }
    ctx.stroke();

    for (const [x, y] of cells) {
      const px0 = layout.ox + x * cell, py0 = layout.oy + y * cell;
      const phase = now / 640 + x * 1.3 + y * 2.1;
      const alpha = 0.16 + 0.13 * (0.5 + 0.5 * Math.sin(phase));
      const sx = px0 + cell * (0.3 + 0.2 * Math.sin(phase * 0.7));
      const sy = py0 + cell * (0.62 + 0.12 * Math.cos(phase * 0.9));
      ctx.fillStyle = rgba("#bff4ff", alpha);
      ctx.beginPath();
      ctx.ellipse(sx, sy, cell * 0.1, cell * 0.026, 0, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    ctx.strokeStyle = "rgba(3,12,22,0.38)";
    ctx.lineWidth = Math.max(1, cell * 0.03);
    for (const [x, y] of cells) {
      const px0 = layout.ox + x * cell, py0 = layout.oy + y * cell;
      const up = y > 0 && (map[y - 1] || "")[x] === "~";
      const down = y < GRID_H - 1 && (map[y + 1] || "")[x] === "~";
      if (!up) { ctx.beginPath(); ctx.moveTo(px0, py0); ctx.lineTo(px0 + cell, py0); ctx.stroke(); }
      if (!down) { ctx.beginPath(); ctx.moveTo(px0, py0 + cell); ctx.lineTo(px0 + cell, py0 + cell); ctx.stroke(); }
    }
  }

  function drawBushes(ctx, layout, map, now) {
    const cell = layout.cell;
    for (let y = 0; y < GRID_H; y += 1) {
      const row = map[y] || "";
      for (let x = 0; x < GRID_W; x += 1) {
        if (row[x] !== "*") continue;
        const px0 = layout.ox + x * cell, py0 = layout.oy + y * cell;
        const sway = Math.sin(now / 920 + x * 0.75 + y * 0.6) * cell * 0.025;
        const cx = px0 + cell * 0.5 + sway, cy = py0 + cell * 0.5;
        ctx.save();
        ctx.fillStyle = "rgba(0,0,0,0.28)";
        ctx.beginPath();
        ctx.ellipse(cx + cell * 0.03, cy + cell * 0.24, cell * 0.38, cell * 0.15, 0, 0, Math.PI * 2);
        ctx.fill();
        const clusters = [
          [0.3, 0.42, 0.3, "#1d5b3c"],
          [0.66, 0.38, 0.29, "#24724a"],
          [0.5, 0.64, 0.33, "#2b8a58"],
          [0.78, 0.64, 0.22, "#1f6742"],
          [0.22, 0.68, 0.22, "#216b45"],
        ];
        for (const [dx, dy, radius, color] of clusters) {
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(px0 + cell * dx + sway * (dy + 0.3), py0 + cell * dy, cell * radius, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.globalCompositeOperation = "lighter";
        ctx.fillStyle = "rgba(132,255,176,0.12)";
        ctx.beginPath();
        ctx.arc(px0 + cell * 0.42 + sway, py0 + cell * 0.34, cell * 0.15, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "rgba(210,255,220,0.12)";
        ctx.beginPath();
        ctx.arc(px0 + cell * 0.7 + sway, py0 + cell * 0.5, cell * 0.06, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }
  }

  function tankIsInBush(map, tank) {
    if (!map) return false;
    const x = Math.floor(tank.x), y = Math.floor(tank.y);
    if (y < 0 || y >= map.length) return false;
    return (map[y] || "")[x] === "*";
  }

  function syncRenderTanks(pair) {
    if (!pair || !pair.b) {
      state.renderTanks.clear();
      return;
    }
    const seen = new Set();
    const aById = new Map((pair.a?.tanks || []).map((tank) => [tank.id, tank]));
    const tt = Math.min(pair.t, 1.25);
    for (const tank of pair.b.tanks || []) {
      seen.add(tank.id);
      const aTank = aById.get(tank.id);
      let render;
      const moved = aTank ? Math.hypot(tank.x - aTank.x, tank.y - aTank.y) : Infinity;
      if (!aTank || !aTank.alive || moved > 2.5) {
        // Новый танк или возрождение: не тащим его с места прошлой смерти.
        render = { x: tank.x, y: tank.y, hull: tank.hull, turret: tank.turret };
      } else {
        render = {
          x: lerp(aTank.x, tank.x, tt),
          y: lerp(aTank.y, tank.y, tt),
          hull: aTank.hull + angleDelta(aTank.hull, tank.hull) * tt,
          turret: aTank.turret + angleDelta(aTank.turret, tank.turret) * tt,
        };
      }
      // В режиме мыши свой прицел должен следовать за курсором без задержки
      // на сеть и интерполяцию.
      if (
        tank.id === state.playerId &&
        tank.alive &&
        state.controlMode === "mouse" &&
        state.pointer.inside
      ) {
        const aim = worldFromScreen(state.pointer.x, state.pointer.y);
        const dx = aim.x - render.x;
        const dy = aim.y - render.y;
        if (dx * dx + dy * dy > 0.0025) render.turret = Math.atan2(dy, dx);
      }
      state.renderTanks.set(tank.id, render);
    }
    for (const id of Array.from(state.renderTanks.keys())) {
      if (!seen.has(id)) state.renderTanks.delete(id);
    }
  }

  function getRenderBullets(pair, snapshot) {
    if (!pair) return snapshot.bullets || [];
    const aBullets = pair.a.bullets || [];
    const bBullets = pair.b.bullets || [];
    const aById = new Map(aBullets.map((bullet) => [bullet.id, bullet]));
    const bIds = new Set(bBullets.map((bullet) => bullet.id));
    const out = [];
    for (const bullet of bBullets) {
      const prev = aById.get(bullet.id);
      if (prev) {
        out.push({
          id: bullet.id,
          x: lerp(prev.x, bullet.x, pair.t),
          y: lerp(prev.y, bullet.y, pair.t),
          vx: bullet.vx,
          vy: bullet.vy,
        });
      } else {
        // Снаряд появился между двумя снимками: дорисовываем его назад
        // по направлению полёта, пока время отрисовки не дошло до снимка.
        const back = clamp(pair.b.time - pair.renderTime, 0, 0.05);
        out.push({
          id: bullet.id,
          x: bullet.x - bullet.vx * back,
          y: bullet.y - bullet.vy * back,
          vx: bullet.vx,
          vy: bullet.vy,
        });
      }
    }
    if (pair.t < 1) {
      // Снаряд уже попал в цель в следующем снимке — показываем его полёт
      // до момента попадания.
      for (const prev of aBullets) {
        if (bIds.has(prev.id)) continue;
        const fwd = clamp(pair.renderTime - pair.a.time, 0, 0.05);
        out.push({
          id: prev.id,
          x: prev.x + prev.vx * fwd,
          y: prev.y + prev.vy * fwd,
          vx: prev.vx,
          vy: prev.vy,
        });
      }
    }
    return out;
  }

  function drawTankTrack(ctx, cell, y, offset) {
    const w = cell * 0.9, h = cell * 0.155;
    const x = -w / 2;
    const metal = ctx.createLinearGradient(0, y, 0, y + h);
    metal.addColorStop(0, "#33475b");
    metal.addColorStop(0.5, "#111c27");
    metal.addColorStop(1, "#070d14");
    ctx.fillStyle = metal;
    roundRect(ctx, x, y, w, h, h / 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(135,170,200,0.22)";
    ctx.lineWidth = Math.max(1, cell * 0.018);
    roundRect(ctx, x, y, w, h, h / 2);
    ctx.stroke();

    ctx.save();
    roundRect(ctx, x, y, w, h, h / 2);
    ctx.clip();
    ctx.fillStyle = "rgba(170,198,225,0.22)";
    for (let i = -1; i < 10; i += 1) {
      const tx = x + ((i * cell * 0.11 + offset) % (w + cell * 0.06));
      ctx.fillRect(tx, y + h * 0.2, Math.max(1, cell * 0.024), h * 0.6);
    }
    ctx.restore();

    ctx.fillStyle = "rgba(7,14,22,0.65)";
    for (const wx of [-0.29, 0, 0.29]) {
      ctx.beginPath();
      ctx.arc(wx * cell, y + h / 2, h * 0.3, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function drawTank(ctx, layout, tank, render, now) {
    const cell = layout.cell;
    const [px0, py0] = px(layout, render.x, render.y);
    const isMe = tank.id === state.playerId;
    const base = tank.color || "#5fd6ff";
    const baseLight = lighten(base, 0.42);
    const baseDark = darken(base, 0.52);
    const treadOffset = ((render.x + render.y) * cell * 1.8) % Math.max(1, cell * 0.22);
    ctx.save();
    ctx.translate(px0, py0);
    ctx.save();
    ctx.scale(1.35, 1.35);

    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    const ground = ctx.createRadialGradient(0, 0, cell * 0.05, 0, 0, cell * 0.62);
    ground.addColorStop(0, rgba(base, isMe ? 0.2 : 0.1));
    ground.addColorStop(1, rgba(base, 0));
    ctx.fillStyle = ground;
    ctx.beginPath();
    ctx.arc(0, 0, cell * 0.62, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    if (isMe) {
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      const aura = ctx.createRadialGradient(0, 0, cell * 0.12, 0, 0, cell * 0.9);
      aura.addColorStop(0, rgba(base, 0.18));
      aura.addColorStop(0.55, rgba(base, 0.06));
      aura.addColorStop(1, rgba(base, 0));
      ctx.fillStyle = aura;
      ctx.beginPath();
      ctx.arc(0, 0, cell * 0.9, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    ctx.save();
    ctx.rotate(render.hull);
    ctx.fillStyle = "rgba(0,0,0,0.42)";
    ctx.beginPath();
    ctx.ellipse(0, cell * 0.1, cell * 0.49, cell * 0.31, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    ctx.save();
    ctx.rotate(render.hull);
    drawTankTrack(ctx, cell, -cell * 0.37, treadOffset);
    drawTankTrack(ctx, cell, cell * 0.215, treadOffset);

    const hull = ctx.createLinearGradient(0, -cell * 0.27, 0, cell * 0.27);
    hull.addColorStop(0, baseLight);
    hull.addColorStop(0.35, base);
    hull.addColorStop(0.72, darken(base, 0.28));
    hull.addColorStop(1, baseDark);
    ctx.fillStyle = hull;
    roundRect(ctx, -cell * 0.33, -cell * 0.255, cell * 0.66, cell * 0.51, cell * 0.13);
    ctx.fill();
    ctx.strokeStyle = "rgba(2,8,14,0.62)";
    ctx.lineWidth = Math.max(1, cell * 0.03);
    roundRect(ctx, -cell * 0.33, -cell * 0.255, cell * 0.66, cell * 0.51, cell * 0.13);
    ctx.stroke();

    ctx.fillStyle = "rgba(255,255,255,0.2)";
    roundRect(ctx, -cell * 0.25, -cell * 0.205, cell * 0.5, cell * 0.105, cell * 0.05);
    ctx.fill();

    ctx.strokeStyle = "rgba(0,0,0,0.22)";
    ctx.lineWidth = Math.max(1, cell * 0.02);
    ctx.beginPath();
    ctx.moveTo(-cell * 0.2, cell * 0.135);
    ctx.lineTo(cell * 0.15, cell * 0.135);
    ctx.stroke();

    ctx.strokeStyle = "rgba(255,255,255,0.38)";
    ctx.lineWidth = Math.max(1, cell * 0.03);
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(cell * 0.18, -cell * 0.13);
    ctx.lineTo(cell * 0.255, 0);
    ctx.lineTo(cell * 0.18, cell * 0.13);
    ctx.stroke();

    ctx.fillStyle = rgba(baseLight, 0.9);
    ctx.shadowColor = base;
    ctx.shadowBlur = cell * 0.28;
    ctx.beginPath();
    ctx.arc(-cell * 0.23, 0, Math.max(1.2, cell * 0.035), 0, Math.PI * 2);
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.restore();

    ctx.save();
    ctx.rotate(render.turret);
    ctx.fillStyle = "rgba(0,0,0,0.3)";
    roundRect(ctx, cell * 0.03, -cell * 0.045 + cell * 0.035, cell * 0.58, cell * 0.11, cell * 0.05);
    ctx.fill();
    const barrel = ctx.createLinearGradient(0, -cell * 0.07, 0, cell * 0.07);
    barrel.addColorStop(0, baseLight);
    barrel.addColorStop(0.48, base);
    barrel.addColorStop(1, baseDark);
    ctx.fillStyle = barrel;
    roundRect(ctx, cell * 0.02, -cell * 0.058, cell * 0.6, cell * 0.116, cell * 0.05);
    ctx.fill();
    ctx.strokeStyle = "rgba(2,8,14,0.55)";
    ctx.lineWidth = Math.max(1, cell * 0.022);
    roundRect(ctx, cell * 0.02, -cell * 0.058, cell * 0.6, cell * 0.116, cell * 0.05);
    ctx.stroke();
    ctx.fillStyle = darken(base, 0.4);
    roundRect(ctx, cell * 0.55, -cell * 0.082, cell * 0.1, cell * 0.164, cell * 0.045);
    ctx.fill();
    ctx.fillStyle = rgba(baseLight, 0.85);
    roundRect(ctx, cell * 0.63, -cell * 0.04, cell * 0.018, cell * 0.08, cell * 0.009);
    ctx.fill();

    const turret = ctx.createRadialGradient(-cell * 0.07, -cell * 0.08, cell * 0.015, 0, 0, cell * 0.27);
    turret.addColorStop(0, lighten(base, 0.5));
    turret.addColorStop(0.45, base);
    turret.addColorStop(1, darken(base, 0.42));
    ctx.fillStyle = turret;
    ctx.beginPath();
    ctx.arc(0, 0, cell * 0.235, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(2,8,14,0.6)";
    ctx.lineWidth = Math.max(1, cell * 0.028);
    ctx.stroke();

    ctx.fillStyle = "rgba(4,11,18,0.76)";
    ctx.beginPath();
    ctx.arc(-cell * 0.04, -cell * 0.025, cell * 0.105, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.24)";
    ctx.lineWidth = Math.max(1, cell * 0.018);
    ctx.stroke();

    ctx.fillStyle = rgba(baseLight, 0.95);
    ctx.shadowColor = base;
    ctx.shadowBlur = cell * 0.32;
    ctx.beginPath();
    ctx.arc(cell * 0.075, -cell * 0.065, Math.max(1.1, cell * 0.035), 0, Math.PI * 2);
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.restore();

    if (tank.shield) {
      const pulse = 0.5 + 0.5 * Math.sin(now / 170);
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      ctx.strokeStyle = rgba("#63d7ff", 0.55 + pulse * 0.35);
      ctx.lineWidth = Math.max(1.5, cell * 0.045);
      ctx.shadowColor = "#63d7ff";
      ctx.shadowBlur = cell * 0.45;
      ctx.beginPath();
      ctx.arc(0, 0, cell * (0.58 + pulse * 0.025), 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([cell * 0.08, cell * 0.12]);
      ctx.lineWidth = Math.max(1, cell * 0.02);
      ctx.beginPath();
      ctx.arc(0, 0, cell * 0.7, now / 900, now / 900 + Math.PI * 1.45);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();
    }

    const effects = tank.effects || {};
    let arcIndex = 0;
    for (const kind of Object.keys(effects)) {
      const color = powerupColor(kind);
      const frac = clamp(effects[kind] / 8, 0, 1);
      const radius = cell * (0.62 + arcIndex * 0.075);
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      ctx.strokeStyle = rgba(color, 0.9);
      ctx.lineWidth = Math.max(1.4, cell * 0.04);
      ctx.shadowColor = color;
      ctx.shadowBlur = cell * 0.32;
      ctx.beginPath();
      ctx.arc(0, 0, radius, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * frac);
      ctx.stroke();
      ctx.restore();
      arcIndex += 1;
    }

    if (isMe) {
      ctx.save();
      ctx.strokeStyle = rgba(baseLight, 0.66);
      ctx.lineWidth = Math.max(1, cell * 0.025);
      ctx.setLineDash([cell * 0.13, cell * 0.11]);
      ctx.beginPath();
      ctx.arc(0, 0, cell * 0.73, now / 1300, now / 1300 + Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();
    }

    ctx.restore();

    const fontSize = Math.max(10, Math.min(13, cell * 0.38));
    const font = getComputedStyle(document.body).fontFamily || "sans-serif";
    ctx.font = `700 ${fontSize}px ${font}`;
    const text = tank.name + (isMe ? " · ВЫ" : "");
    const textW = ctx.measureText(text).width;
    const dot = Math.max(2, cell * 0.045);
    const gap = cell * 0.055;
    const padX = Math.max(5, cell * 0.12);
    const padY = Math.max(3, cell * 0.065);
    const centerY = -cell * 1.02;
    const boxW = textW + dot + gap + padX * 2;
    const boxH = fontSize + padY * 2;
    const boxX = -boxW / 2;
    const boxY = centerY - boxH / 2;
    ctx.fillStyle = "rgba(5,13,23,0.82)";
    roundRect(ctx, boxX, boxY, boxW, boxH, boxH / 2);
    ctx.fill();
    ctx.strokeStyle = isMe ? rgba(baseLight, 0.7) : rgba(base, 0.35);
    ctx.lineWidth = Math.max(1, cell * 0.016);
    roundRect(ctx, boxX, boxY, boxW, boxH, boxH / 2);
    ctx.stroke();
    ctx.fillStyle = baseLight;
    ctx.beginPath();
    ctx.arc(boxX + padX + dot / 2, centerY, dot / 2, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = isMe ? "#ffffff" : "#d9edff";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(text, boxX + padX + dot + gap, centerY + 0.5);
    ctx.restore();
  }

  function drawBullets(ctx, layout, bullets, now) {
    const cell = layout.cell;
    for (const bullet of bullets || []) {
      const [px0, py0] = px(layout, bullet.x, bullet.y);
      const len = cell * 0.46;
      const hyp = Math.hypot(bullet.vx, bullet.vy) || 1;
      const nx = bullet.vx / hyp, ny = bullet.vy / hyp;
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      const trail = ctx.createLinearGradient(px0 - nx * len, py0 - ny * len, px0, py0);
      trail.addColorStop(0, "rgba(255,190,90,0)");
      trail.addColorStop(0.55, "rgba(255,205,110,0.32)");
      trail.addColorStop(1, "rgba(255,246,205,0.95)");
      ctx.strokeStyle = trail;
      ctx.lineWidth = Math.max(2, cell * 0.085);
      ctx.lineCap = "round";
      ctx.shadowColor = "#ffb84d";
      ctx.shadowBlur = cell * 0.55;
      ctx.beginPath();
      ctx.moveTo(px0 - nx * len, py0 - ny * len);
      ctx.lineTo(px0, py0);
      ctx.stroke();

      const glow = ctx.createRadialGradient(px0, py0, 0, px0, py0, cell * 0.28);
      glow.addColorStop(0, "rgba(255,248,220,0.95)");
      glow.addColorStop(0.35, "rgba(255,200,110,0.5)");
      glow.addColorStop(1, "rgba(255,170,60,0)");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(px0, py0, cell * 0.28, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#fffbe8";
      ctx.beginPath();
      ctx.arc(px0, py0, Math.max(1.8, cell * 0.065), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  }

  function drawPowerupGlyph(ctx, kind, size) {
    ctx.save();
    ctx.fillStyle = "rgba(255,255,255,0.96)";
    ctx.strokeStyle = "rgba(255,255,255,0.96)";
    ctx.lineWidth = Math.max(1, size * 0.15);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (kind === "shield") {
      ctx.beginPath();
      ctx.moveTo(0, -size * 0.72);
      ctx.lineTo(size * 0.55, -size * 0.38);
      ctx.lineTo(size * 0.46, size * 0.26);
      ctx.quadraticCurveTo(0, size * 0.72, -size * 0.46, size * 0.26);
      ctx.lineTo(-size * 0.55, -size * 0.38);
      ctx.closePath();
      ctx.fill();
    } else if (kind === "speed") {
      ctx.beginPath();
      ctx.moveTo(-size * 0.12, -size * 0.72);
      ctx.lineTo(size * 0.58, -size * 0.72);
      ctx.lineTo(size * 0.06, -size * 0.08);
      ctx.lineTo(size * 0.48, -size * 0.08);
      ctx.lineTo(-size * 0.46, size * 0.76);
      ctx.lineTo(-size * 0.08, size * 0.02);
      ctx.lineTo(-size * 0.5, size * 0.02);
      ctx.closePath();
      ctx.fill();
    } else if (kind === "rapid") {
      ctx.beginPath();
      ctx.moveTo(-size * 0.55, -size * 0.48);
      ctx.lineTo(size * 0.06, 0);
      ctx.lineTo(-size * 0.55, size * 0.48);
      ctx.moveTo(size * 0.02, -size * 0.48);
      ctx.lineTo(size * 0.6, 0);
      ctx.lineTo(size * 0.02, size * 0.48);
      ctx.stroke();
    } else {
      for (const dx of [-0.42, 0, 0.42]) {
        roundRect(ctx, size * dx - size * 0.12, -size * 0.6, size * 0.24, size * 1.05, size * 0.11);
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(size * dx - size * 0.12, -size * 0.6);
        ctx.lineTo(size * dx, -size * 0.86);
        ctx.lineTo(size * dx + size * 0.12, -size * 0.6);
        ctx.closePath();
        ctx.fill();
      }
    }
    ctx.restore();
  }

  function drawPowerups(ctx, layout, powerups, now) {
    const cell = layout.cell;
    for (const powerup of powerups || []) {
      const [px0, py0] = px(layout, powerup.x, powerup.y);
      const color = powerupColor(powerup.kind);
      const pulse = 0.5 + 0.5 * Math.sin(now / 260 + powerup.id);
      const bob = Math.sin(now / 430 + powerup.id) * cell * 0.045;
      ctx.save();
      ctx.translate(px0, py0 + bob);

      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, cell * 0.72);
      halo.addColorStop(0, rgba(color, 0.24 + pulse * 0.08));
      halo.addColorStop(0.5, rgba(color, 0.08));
      halo.addColorStop(1, rgba(color, 0));
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(0, 0, cell * 0.72, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      ctx.save();
      ctx.rotate(now / 1900 + powerup.id);
      ctx.strokeStyle = rgba(color, 0.55);
      ctx.lineWidth = Math.max(1, cell * 0.025);
      ctx.beginPath();
      for (let i = 0; i < 6; i += 1) {
        const angle = -Math.PI / 2 + i * Math.PI / 3;
        const radius = cell * (0.47 + pulse * 0.02);
        const vx = Math.cos(angle) * radius, vy = Math.sin(angle) * radius;
        if (i === 0) ctx.moveTo(vx, vy); else ctx.lineTo(vx, vy);
      }
      ctx.closePath();
      ctx.stroke();
      ctx.restore();

      const size = cell * (0.355 + pulse * 0.012);
      const panel = ctx.createLinearGradient(0, -size, 0, size);
      panel.addColorStop(0, rgba(color, 0.34));
      panel.addColorStop(0.55, "rgba(9,21,34,0.92)");
      panel.addColorStop(1, "rgba(4,11,19,0.96)");
      ctx.fillStyle = panel;
      roundRect(ctx, -size, -size, size * 2, size * 2, size * 0.42);
      ctx.fill();
      ctx.strokeStyle = rgba(color, 0.9);
      ctx.lineWidth = Math.max(1.4, cell * 0.035);
      ctx.shadowColor = color;
      ctx.shadowBlur = cell * 0.35;
      roundRect(ctx, -size, -size, size * 2, size * 2, size * 0.42);
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "rgba(255,255,255,0.12)";
      roundRect(ctx, -size * 0.68, -size * 0.72, size * 1.36, size * 0.34, size * 0.17);
      ctx.fill();
      drawPowerupGlyph(ctx, powerup.kind, size * 0.72);
      ctx.restore();
    }
  }

  function drawEffects(ctx, layout, now) {
    const cell = layout.cell;
    state.effects = state.effects.filter((effect) => now < effect.start + effect.duration);
    for (const effect of state.effects) {
      const t = clamp((now - effect.start) / effect.duration, 0, 1);
      const [px0, py0] = px(layout, effect.x, effect.y);
      ctx.save();
      if (effect.kind === "muzzle") {
        const alpha = 1 - t;
        ctx.translate(px0, py0);
        ctx.rotate(effect.angle);
        ctx.globalCompositeOperation = "lighter";
        const glow = ctx.createRadialGradient(cell * 0.55, 0, 0, cell * 0.55, 0, cell * 0.5);
        glow.addColorStop(0, rgba(effect.color, alpha * 0.9));
        glow.addColorStop(0.45, rgba(effect.color, alpha * 0.35));
        glow.addColorStop(1, rgba(effect.color, 0));
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(cell * 0.55, 0, cell * 0.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = `rgba(255,248,220,${alpha * 0.95})`;
        ctx.beginPath();
        ctx.moveTo(cell * 0.62, 0);
        ctx.lineTo(cell * 0.42, -cell * 0.11 * (1 - t * 0.4));
        ctx.lineTo(cell * 0.46, 0);
        ctx.lineTo(cell * 0.42, cell * 0.11 * (1 - t * 0.4));
        ctx.closePath();
        ctx.fill();
      } else if (effect.kind === "ring") {
        ctx.globalCompositeOperation = "lighter";
        ctx.strokeStyle = rgba(effect.color, (1 - t) * 0.85);
        ctx.lineWidth = Math.max(1.5, cell * 0.075 * (1 - t));
        ctx.shadowColor = effect.color;
        ctx.shadowBlur = cell * 0.5;
        ctx.beginPath();
        ctx.arc(px0, py0, cell * (0.28 + t * 1.5), 0, Math.PI * 2);
        ctx.stroke();
      } else if (effect.kind === "explosion") {
        ctx.globalCompositeOperation = "lighter";
        const radius = cell * (0.2 + t * 1.35);
        const grad = ctx.createRadialGradient(px0, py0, 0, px0, py0, radius);
        grad.addColorStop(0, `rgba(255,255,225,${(1 - t) * 0.95})`);
        grad.addColorStop(0.28, rgba(effect.color, (1 - t) * 0.8));
        grad.addColorStop(0.65, rgba(effect.color, (1 - t) * 0.28));
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(px0, py0, radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = rgba("#ffd88a", (1 - t) * 0.7);
        ctx.lineWidth = Math.max(1, cell * 0.06 * (1 - t));
        ctx.beginPath();
        ctx.arc(px0, py0, cell * (0.35 + t * 1.9), 0, Math.PI * 2);
        ctx.stroke();
      } else if (effect.kind === "burst") {
        ctx.globalCompositeOperation = "lighter";
        ctx.shadowColor = effect.color;
        ctx.shadowBlur = cell * 0.28;
        for (const part of effect.parts || []) {
          const p = t * t;
          const d = effect.duration / 1000;
          const bx = px0 + part.dx * cell * t * 2.5;
          const by = py0 + part.dy * cell * t * 2.5 + cell * d * 0.8 * p;
          ctx.fillStyle = rgba(effect.color, (1 - t) * 0.9);
          ctx.beginPath();
          ctx.arc(bx, by, Math.max(1, cell * part.size * (1 - t * 0.55)), 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.restore();
    }
  }

  function drawAimReticle(ctx, layout, now) {
    if (state.controlMode !== "mouse" || !isGameActive() || !state.pointer.inside) return;
    const me = (state.latestSnapshot?.tanks || []).find((tank) => tank.id === state.playerId);
    if (!me || !me.alive) return;
    const cell = layout.cell;
    const x = state.pointer.x, y = state.pointer.y;
    const pulse = 0.5 + 0.5 * Math.sin(now / 280);
    ctx.save();
    ctx.translate(x, y);
    ctx.globalCompositeOperation = "lighter";
    const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, cell * 0.65);
    halo.addColorStop(0, "rgba(95,214,255,0.14)");
    halo.addColorStop(0.55, "rgba(95,214,255,0.04)");
    halo.addColorStop(1, "rgba(95,214,255,0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(0, 0, cell * 0.65, 0, Math.PI * 2);
    ctx.fill();

    ctx.strokeStyle = "rgba(95,214,255,0.78)";
    ctx.lineWidth = Math.max(1.2, cell * 0.03);
    ctx.lineCap = "round";
    for (let i = 0; i < 4; i += 1) {
      const start = i * Math.PI / 2 + now / 1300;
      ctx.beginPath();
      ctx.arc(0, 0, cell * (0.29 + pulse * 0.025), start, start + 0.44);
      ctx.stroke();
    }
    ctx.save();
    ctx.rotate(-now / 1700);
    ctx.strokeStyle = "rgba(95,214,255,0.32)";
    ctx.lineWidth = Math.max(1, cell * 0.018);
    ctx.setLineDash([cell * 0.07, cell * 0.13]);
    ctx.beginPath();
    ctx.arc(0, 0, cell * 0.48, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.restore();
    ctx.fillStyle = "rgba(255,255,255,0.96)";
    ctx.beginPath();
    ctx.arc(0, 0, Math.max(1.4, cell * 0.035), 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(95,214,255,0.55)";
    ctx.lineWidth = Math.max(1, cell * 0.018);
    const tick = cell * 0.13;
    ctx.beginPath();
    ctx.moveTo(-tick, 0); ctx.lineTo(-tick * 0.55, 0);
    ctx.moveTo(tick * 0.55, 0); ctx.lineTo(tick, 0);
    ctx.moveTo(0, -tick); ctx.lineTo(0, -tick * 0.55);
    ctx.moveTo(0, tick * 0.55); ctx.lineTo(0, tick);
    ctx.stroke();
    ctx.restore();
  }

  function updateAimCursor() {
    const aiming = state.screen === "game" && state.stateName === "playing" && state.controlMode === "mouse";
    if (state.aimingCursor === aiming) return;
    state.aimingCursor = aiming;
    dom.canvas.classList.toggle("aiming", aiming);
  }

  function drawArenaShadow(ctx, layout) {
    const cell = layout.cell;
    const x = layout.ox, y = layout.oy;
    const w = GRID_W * cell, h = GRID_H * cell;
    const radius = Math.min(26, cell * 0.8);
    ctx.save();
    ctx.shadowColor = "rgba(95,214,255,0.2)";
    ctx.shadowBlur = cell * 2.4;
    ctx.fillStyle = "rgba(2,7,12,0.72)";
    roundRect(ctx, x, y, w, h, radius);
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.strokeStyle = "rgba(95,214,255,0.2)";
    ctx.lineWidth = 1.2;
    roundRect(ctx, x + 0.5, y + 0.5, w - 1, h - 1, radius);
    ctx.stroke();
    ctx.restore();
  }

  function drawArenaFrame(ctx, layout, now) {
    const cell = layout.cell;
    const x = layout.ox, y = layout.oy;
    const w = GRID_W * cell, h = GRID_H * cell;
    const radius = Math.min(26, cell * 0.8);
    ctx.save();
    ctx.strokeStyle = "rgba(95,214,255,0.28)";
    ctx.lineWidth = 1.4;
    roundRect(ctx, x + 0.7, y + 0.7, w - 1.4, h - 1.4, radius);
    ctx.stroke();

    const pad = Math.max(3, cell * 0.22);
    const len = Math.min(cell * 1.15, 34);
    ctx.strokeStyle = "rgba(255,180,84,0.66)";
    ctx.lineWidth = Math.max(1.5, cell * 0.055);
    ctx.lineCap = "round";
    const corners = [
      [x, y, 1, 1],
      [x + w, y, -1, 1],
      [x, y + h, 1, -1],
      [x + w, y + h, -1, -1],
    ];
    for (const [cx, cy, dx, dy] of corners) {
      ctx.beginPath();
      ctx.moveTo(cx + dx * pad, cy + dy * (pad + len));
      ctx.lineTo(cx + dx * pad, cy + dy * pad);
      ctx.lineTo(cx + dx * (pad + len), cy + dy * pad);
      ctx.stroke();
    }

    const scan = (now / 6200) % 1;
    const sy = y + h * scan;
    const line = ctx.createLinearGradient(x, sy, x + w, sy);
    line.addColorStop(0, "rgba(95,214,255,0)");
    line.addColorStop(0.5, "rgba(95,214,255,0.075)");
    line.addColorStop(1, "rgba(95,214,255,0)");
    ctx.fillStyle = line;
    ctx.fillRect(x, sy, w, Math.max(1, cell * 0.035));
    ctx.restore();
  }

  function drawScene(now) {
    const ctx = state.ctx;
    if (!ctx) return;
    const dpr = state.view.dpr || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, state.view.width, state.view.height);
    drawBackdrop(ctx, state.layout);
    const layout = state.layout;
    const showGame = (state.screen === "game" || state.screen === "result") && state.latestSnapshot;
    if (!showGame) {
      drawIdle(ctx, layout);
      drawEffects(ctx, layout, now);
      updateAimCursor();
      return;
    }
    const pair = getRenderPair(now);
    const snapshot = (pair && pair.b) || state.latestSnapshot;
    if (!snapshot) { drawIdle(ctx, layout); updateAimCursor(); return; }
    // Карта меняется в момент попадания: до следующего ключевого снимка
    // показываем старую, чтобы кирпич не исчезал раньше снаряда.
    const map = (pair && pair.t < 1 ? pair.a.map : snapshot.map) || snapshot.map || [];
    syncRenderTanks(pair);

    let shakeX = 0, shakeY = 0;
    const remaining = state.shakeUntil - now;
    if (remaining > 0) {
      const power = state.shakePower * layout.cell * (remaining / 360);
      shakeX = (Math.random() * 2 - 1) * power;
      shakeY = (Math.random() * 2 - 1) * power;
    }
    ctx.save();
    ctx.translate(shakeX, shakeY);
    drawArenaShadow(ctx, layout);
    drawMapLayer(ctx, layout, map);
    drawWater(ctx, layout, map, now);
    drawArenaFrame(ctx, layout, now);

    const aTanks = new Map((pair?.a?.tanks || []).map((t) => [t.id, t]));
    for (const tank of snapshot.tanks || []) {
      const render = state.renderTanks.get(tank.id);
      if (!render) continue;
      const aTank = aTanks.get(tank.id);
      const visible = tank.alive || Boolean(aTank && aTank.alive && pair && pair.t < 1);
      if (!visible) continue;
      const inBush = tankIsInBush(map, render);
      if (inBush && tank.id !== state.playerId) continue;
      if (inBush && tank.id === state.playerId) ctx.save(), ctx.globalAlpha = 0.58;
      drawTank(ctx, layout, tank, render, now);
      if (inBush && tank.id === state.playerId) ctx.restore();
    }
    drawBullets(ctx, layout, getRenderBullets(pair, snapshot), now);
    drawBushes(ctx, layout, map, now);
    const powerups = (pair && pair.t < 1 ? pair.a.powerups : snapshot.powerups) || [];
    drawPowerups(ctx, layout, powerups, now);
    drawEffects(ctx, layout, now);
    drawAimReticle(ctx, layout, now);
    ctx.restore();
    updateAimCursor();
  }

  function updateHud(force = false) {
    if (state.screen !== "game") return;
    const now = performance.now();
    if (!force && now - state.lastHudAt < 90) return;
    state.lastHudAt = now;
    const snapshot = state.latestSnapshot;
    if (!snapshot) {
      dom.respawnNote.classList.add("hidden");
      return;
    }
    const tanks = (snapshot.tanks || []).slice().sort((a, b) => (b.kills - a.kills) || (a.deaths - b.deaths));
    const frag = document.createDocumentFragment();
    for (const tank of tanks) {
      const row = document.createElement("div");
      row.className = `score-row ${tank.id === state.playerId ? "me" : ""} ${tank.alive ? "" : "dead"}`;
      const dot = document.createElement("span");
      dot.className = "score-dot";
      dot.style.background = tank.color;
      const name = document.createElement("span");
      name.className = "score-name";
      name.textContent = tank.name;
      const kills = document.createElement("span");
      kills.className = "score-kills";
      kills.textContent = String(tank.kills);
      row.append(dot, name, kills);
      frag.appendChild(row);
    }
    dom.scoreboard.replaceChildren(frag);

    const me = (snapshot.tanks || []).find((t) => t.id === state.playerId);
    if (!me) {
      dom.respawnNote.textContent = "Вы вступите в следующий матч";
      dom.respawnNote.classList.remove("hidden");
    } else if (!me.alive) {
      dom.respawnNote.textContent = `Возрождение через ${Math.max(0, me.respawnIn || 0).toFixed(1)} с`;
      dom.respawnNote.classList.remove("hidden");
    } else {
      dom.respawnNote.classList.add("hidden");
    }
  }

  function flushPendingEvents(now) {
    if (!state.pendingEvents.length) return;
    const due = [];
    const rest = [];
    for (const item of state.pendingEvents) {
      if (item.due <= now) due.push(item);
      else rest.push(item);
    }
    state.pendingEvents = rest;
    for (const item of due) processEvents(item.events);
  }

  // ------------------------------------------------------------------
  // Главный цикл
  // ------------------------------------------------------------------
  function frame(now) {
    const dt = Math.min(0.05, Math.max(0.001, (now - state.lastFrame) / 1000));
    state.idleTime += dt;
    state.lastFrame = now;
    state.layout = computeLayout();
    flushPendingEvents(now);
    drawScene(now);
    if (state.touch.aimActive) updateTouchAimPointer();
    if (state.screen === "game" && state.stateName === "playing") {
      sendInput(now);
      updateHud();
    }
    requestAnimationFrame(frame);
  }

  function init() {
    state.ctx = dom.canvas.getContext("2d");
    state.playerName = accountName() || safeGet("tanki_name") || "";
    dom.nameInput.value = state.playerName;
    dom.soundBtn.textContent = state.sound ? "🔊" : "🔇";
    const params = new URLSearchParams(location.search);
    const urlRoom = (params.get("room") || "").trim().toUpperCase().slice(0, 4);
    const savedRoom = safeGet("tanki_room") || "";
    if (urlRoom) dom.roomInput.value = urlRoom;
    if (savedRoom.length === 4 && state.playerName && (!urlRoom || urlRoom === savedRoom)) {
      state.autoRoom = savedRoom;
      dom.roomInput.value = savedRoom;
      showDisconnect(true);
      dom.disconnectText.textContent = "Возвращаемся в комнату…";
    } else if (savedRoom && urlRoom && savedRoom !== urlRoom) {
      safeRemove("tanki_room");
    } else if (savedRoom && !state.playerName && !urlRoom) {
      dom.roomInput.value = savedRoom;
    }
    if (location.protocol === "file:") {
      showHomeError("Откройте игру через сервер: python3 server.py, затем http://localhost:27413");
    }

    dom.createBtn.addEventListener("click", createRoom);
    dom.joinBtn.addEventListener("click", joinRoom);
    dom.nameInput.addEventListener("input", () => showHomeError(""));
    dom.nameInput.addEventListener("change", () => {
      const name = getName();
      state.playerName = name;
      safeSet("tanki_name", name);
    });
    dom.roomInput.addEventListener("input", () => {
      dom.roomInput.value = dom.roomInput.value.replace(/[^a-zA-Z0-9]/g, "").toUpperCase().slice(0, 4);
      showHomeError("");
    });
    dom.readyBtn.addEventListener("click", toggleReady);
    dom.resultReady.addEventListener("click", toggleReady);
    dom.copyLink.addEventListener("click", copyRoomLink);
    dom.hudLeave.addEventListener("click", leaveRoom);
    dom.lobbyLeave.addEventListener("click", leaveRoom);
    dom.resultLeave.addEventListener("click", leaveRoom);
    dom.disconnectLeave.addEventListener("click", () => {
      state.intentionalLeave = true;
      cleanupAfterLeave();
    });
    dom.soundBtn.addEventListener("click", () => {
      state.sound = !state.sound;
      safeSet("tanki_sound", state.sound ? "on" : "off");
      dom.soundBtn.textContent = state.sound ? "🔊" : "🔇";
      dom.soundBtn.title = state.sound ? "Выключить звук" : "Включить звук";
      if (state.sound) { sfx.ensure(); sfx.click(); }
    });
    dom.modeButtons.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.lobby) return;
        sfx.click();
        send({ type: "set_mode", controlMode: btn.dataset.mode });
      });
    });
    dom.addBot.addEventListener("click", () => {
      if (!state.lobby) return;
      sfx.click();
      send({ type: "add_bot" });
    });

    dom.canvas.addEventListener("pointermove", updatePointer);
    dom.canvas.addEventListener("pointerenter", updatePointer);
    dom.canvas.addEventListener("pointerdown", (event) => {
      updatePointer(event);
      if (event.button !== 0 || !isGameActive()) return;
      sfx.ensure();
      state.mouseDown = true;
      state.keys.add("fire");
      sendInput(performance.now(), true);
    });
    const stopFire = (event) => {
      if (event && event.pointerType === "touch" && state.touch.aimActive) return;
      const wasFiring = state.mouseDown || state.keys.has("fire");
      state.mouseDown = false;
      state.keys.delete("fire");
      if (wasFiring) sendInput(performance.now(), true);
    };
    window.addEventListener("pointerup", stopFire);
    window.addEventListener("pointercancel", stopFire);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    window.addEventListener("blur", () => {
      resetTouchInput();
      state.keys.clear();
      state.mouseDown = false;
    });
    window.addEventListener("resize", resizeCanvas);
    window.addEventListener("orientationchange", () => setTimeout(resizeCanvas, 120));
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) state.lastFrame = performance.now();
    });
    document.addEventListener("pointerdown", () => sfx.ensure(), { once: true });
    document.addEventListener("keydown", () => sfx.ensure(), { once: true });

    setupTouchControls();
    resizeCanvas();
    renderHomeMaps();
    showScreen("home");
    updateServerStatus();
    updateButtons();
    connectWS();
    requestAnimationFrame(frame);
  }

  // Отладочный доступ к состоянию только по явному ?debug=1 (для браузерных тестов).
  if (new URLSearchParams(location.search).has("debug")) {
    window.__tankiDebug = {
      state,
      getRenderPair,
      sampleSnapshots,
      getRenderBullets,
      worldFromScreen,
    };
  }

  init();
})();
