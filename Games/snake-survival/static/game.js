function basePath() {
  const path = location.pathname;
  return path.endsWith("/") ? path : path.slice(0, path.lastIndexOf("/") + 1);
}

(() => {
  "use strict";

  let W = 48;
  let H = 32;
  const INTERP_DELAY = 50;
  const SNAPSHOT_HISTORY_MS = 2200;
  const COLORS = ["#5ee7ff", "#ff5e8a", "#a7ff5e", "#ffb85e"];
  const BOT_TYPE_LABELS = {
    roam: "Гуляющий",
    collect: "Собиратель",
    attack: "Нападающий",
  };
  const BOT_DIFFICULTY_LABELS = {
    easy: "Лёгкий",
    medium: "Средний",
    hard: "Тяжёлый",
  };
  const MODE_LABELS = {
    survival: "Выживание",
    classic: "Классика",
    blitz: "Блиц",
  };
  const botPanels = [];

  const $ = (id) => document.getElementById(id);

  const dom = {
    canvas: $("arena"),
    hud: $("hud"),
    hudRoom: $("hud-room"),
    hudRound: $("hud-round"),
    hudZone: $("hud-zone"),
    zoneWarning: $("zone-warning"),
    pingPill: $("ping-pill"),
    soundBtn: $("sound-btn"),
    hudLeave: $("hud-leave"),
    scoreboard: $("scoreboard"),
    roundBanner: $("round-banner"),
    screenHome: $("screen-home"),
    nameInput: $("name-input"),
    roomNameInput: $("room-name-input"),
    createBtn: $("create-btn"),
    createPanel: $("create-panel"),
    createConfirm: $("create-confirm"),
    createCancel: $("create-cancel"),
    fieldSize: $("field-size"),
    shrinkSpeed: $("shrink-speed"),
    snakeSpeed: $("snake-speed"),
    startLength: $("start-length"),
    targetWins: $("target-wins"),
    gameMode: $("game-mode"),
    roomsList: $("rooms-list"),
    roomsCount: $("rooms-count"),
    roomInput: $("room-input"),
    joinBtn: $("join-btn"),
    homeError: $("home-error"),
    serverDot: $("server-dot"),
    serverStatus: $("server-status"),
    screenLobby: $("screen-lobby"),
    lobbyName: $("lobby-name"),
    lobbyTarget: $("lobby-target"),
    lobbyModeLabel: $("lobby-mode-label"),
    lobbyMode: $("lobby-mode"),
    lobbyCode: $("lobby-code"),
    copyLink: $("copy-link"),
    lobbyPlayers: $("lobby-players"),
    lobbyHint: $("lobby-hint"),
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
    countdownKicker: $("countdown-kicker"),
    countdownNumber: $("countdown-number"),
    disconnectOverlay: $("disconnect-overlay"),
    disconnectText: $("disconnect-text"),
    disconnectLeave: $("disconnect-leave"),
    toast: $("toast"),
    dpad: $("dpad"),
  };

  function safeGet(key) {
    if (window.GamesAccount) return window.GamesAccount.storageGet(key);
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  function safeSet(key, value) {
    if (window.GamesAccount) {
      window.GamesAccount.storageSet(key, value);
      return;
    }
    try {
      localStorage.setItem(key, value);
    } catch {
      /* приватный режим — просто не сохраняем */
    }
  }

  function safeRemove(key) {
    if (window.GamesAccount) {
      window.GamesAccount.storageRemove(key);
      return;
    }
    try {
      localStorage.removeItem(key);
    } catch {
      /* ignore */
    }
  }

  function accountName() {
    const account = window.GamesAccount;
    if (account && account.isLoggedIn()) {
      return account.getUsername().trim().slice(0, 16);
    }
    return "";
  }

  function randomToken() {
    try {
      const bytes = new Uint8Array(24);
      crypto.getRandomValues(bytes);
      return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    } catch {
      let token = "";
      for (let i = 0; i < 40; i += 1) {
        token += Math.floor(Math.random() * 36).toString(36);
      }
      return token;
    }
  }

  function getToken() {
    let token = safeGet("snake_token");
    if (!token || !/^[A-Za-z0-9_-]{8,64}$/.test(token)) {
      token = randomToken();
      safeSet("snake_token", token);
    }
    return token;
  }

  const state = {
    ws: null,
    wsOpen: false,
    connecting: false,
    reconnectTimer: null,
    reconnectAttempts: 0,
    reconnectPending: false,
    intentionalLeave: false,
    botPending: false,
    room: null,
    roomName: "",
    playerId: null,
    playerName: "",
    autoRoom: null,
    token: getToken(),
    rooms: [],
    lobby: null,
    round: null,
    result: null,
    stateName: "home",
    screen: "home",
    fontFamily: "system-ui, sans-serif",
    latestSnapshot: null,
    snapshots: [],
    myAlive: true,
    myDeathNotified: false,
    countdownValue: 0,
    ping: null,
    pingTimer: null,
    pingSeq: 0,
    inputSeq: 0,
    effects: [],
    floaters: [],
    shakeUntil: 0,
    shakePower: 0,
    zoneFlashUntil: 0,
    scoreboardSig: "",
    backdrop: null,
    lastFrame: performance.now(),
    idleTime: 0,
    lastHudAt: 0,
    toastTimer: null,
    bannerTimer: null,
    isTouch:
      window.matchMedia("(pointer: coarse)").matches ||
      navigator.maxTouchPoints > 0,
    sound: safeGet("snake_sound") !== "off",
  };

  // ------------------------------------------------------------------
  // Небольшой синтезатор: никаких внешних аудиофайлов.
  // ------------------------------------------------------------------
  const sfx = {
    ctx: null,
    ensure() {
      if (!state.sound) return;
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtor) return;
      if (!this.ctx) this.ctx = new AudioCtor();
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    },
    tone(freq, duration, type = "sine", volume = 0.025, slideTo = null) {
      if (!state.sound) return;
      this.ensure();
      if (!this.ctx) return;
      const now = this.ctx.currentTime;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(Math.max(20, freq), now);
      if (slideTo) {
        osc.frequency.exponentialRampToValueAtTime(
          Math.max(20, slideTo),
          now + duration
        );
      }
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(volume, now + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + duration + 0.02);
    },
    eat() {
      this.tone(620, 0.07, "square", 0.018, 900);
    },
    death(soft = false) {
      this.tone(soft ? 220 : 180, 0.28, "sawtooth", soft ? 0.012 : 0.025, 60);
    },
    start() {
      this.tone(330, 0.1, "triangle", 0.02);
      setTimeout(() => this.tone(495, 0.12, "triangle", 0.02), 90);
      setTimeout(() => this.tone(660, 0.18, "triangle", 0.025), 190);
    },
    countdown() {
      this.tone(440, 0.07, "square", 0.015);
    },
    shrink() {
      this.tone(120, 0.3, "sawtooth", 0.018, 55);
    },
    win() {
      [523, 659, 784, 1047].forEach((freq, index) => {
        setTimeout(
          () => this.tone(freq, 0.18, "triangle", 0.022),
          index * 100
        );
      });
    },
    lose() {
      this.tone(260, 0.22, "sine", 0.02, 150);
    },
    click() {
      this.tone(480, 0.04, "square", 0.008);
    },
  };

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  const colorCache = new Map();

  function modeLabel(mode) {
    return MODE_LABELS[mode] || MODE_LABELS.survival;
  }

  function currentMode() {
    return (
      state.round?.mode ||
      state.round?.settings?.mode ||
      state.lobby?.settings?.mode ||
      state.lobby?.mode ||
      "survival"
    );
  }

  function setText(element, text) {
    if (element && element.textContent !== text) element.textContent = text;
  }

  function rgba(hex, alpha) {
    let rgb = colorCache.get(hex);
    if (rgb === undefined) {
      const value = String(hex || "").replace("#", "");
      const full =
        value.length === 3
          ? value
              .split("")
              .map((part) => part + part)
              .join("")
          : value;
      const number = parseInt(full, 16);
      if (!Number.isFinite(number)) {
        rgb = "94,231,255";
      } else {
        rgb = `${(number >> 16) & 255},${(number >> 8) & 255},${number & 255}`;
      }
      colorCache.set(hex, rgb);
    }
    return `rgba(${rgb},${alpha})`;
  }

  function formatClock(seconds) {
    const value = Math.max(0, Math.ceil(seconds));
    return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
  }

  function formatDuration(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    if (value < 60) return `${value.toFixed(value < 10 ? 1 : 0)} с`;
    return formatClock(value);
  }

  function showHomeError(message) {
    dom.homeError.textContent = message || "";
  }

  function toast(message) {
    dom.toast.textContent = message;
    dom.toast.classList.add("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      dom.toast.classList.remove("show");
    }, 2800);
  }

  function hideToast() {
    dom.toast.classList.remove("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = null;
  }

  // ------------------------------------------------------------------
  // Сеть
  // ------------------------------------------------------------------
  function connectWS() {
    if (
      state.ws &&
      (state.ws.readyState === WebSocket.OPEN ||
        state.ws.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = null;
    state.connecting = true;
    updateServerStatus();

    let socket;
    try {
      const protocol = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${protocol}://${location.host}${basePath()}ws`);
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
        state.reconnectPending = true;
        showDisconnect(true);
        setDisconnectText("Возвращаемся в комнату…");
        send({
          type: "join",
          room,
          name: state.playerName || getName(),
          token: state.token,
        });
      } else {
        hideDisconnect();
      }
    };
    socket.onmessage = (event) => {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message && typeof message === "object") handleMessage(message);
    };
    socket.onerror = () => {
      /* onclose сделает всю работу */
    };
    socket.onclose = () => {
      state.wsOpen = false;
      state.connecting = false;
      state.ws = null;
      stopPing();
      updateServerStatus();
      updateButtons();
      if (state.intentionalLeave) return;
      if (state.room || state.autoRoom) {
        showDisconnect(true);
        setDisconnectText("Переподключаемся к комнате…");
      }
      scheduleReconnect();
    };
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
    if (state.pingTimer) {
      clearInterval(state.pingTimer);
      state.pingTimer = null;
    }
    state.ping = null;
    updatePing(null);
  }

  function updatePing(rtt) {
    const label = dom.pingPill.querySelector("b");
    dom.pingPill.classList.remove("warn", "bad");
    if (rtt == null) {
      label.textContent = "—";
      return;
    }
    label.textContent = `${Math.round(rtt)} мс`;
    if (rtt > 140) dom.pingPill.classList.add("bad");
    else if (rtt > 70) dom.pingPill.classList.add("warn");
  }

  function updateServerStatus() {
    dom.serverDot.classList.remove("online", "offline");
    if (state.wsOpen) {
      dom.serverDot.classList.add("online");
      dom.serverStatus.textContent = state.room
        ? `Сервер онлайн · комната ${state.room}`
        : "Сервер онлайн · готов к игре";
    } else if (state.connecting) {
      dom.serverStatus.textContent = "Подключение к серверу…";
    } else {
      dom.serverDot.classList.add("offline");
      dom.serverStatus.textContent = "Нет связи с сервером — переподключаемся…";
    }
  }

  function updateButtons() {
    dom.createBtn.disabled = !state.wsOpen;
    dom.joinBtn.disabled = !state.wsOpen;
    dom.readyBtn.disabled = !state.wsOpen;
    dom.resultReady.disabled = !state.wsOpen;
    if (dom.lobbyMode) syncLobbyMode();
    renderRooms();
  }

  function getName() {
    const account = accountName();
    if (account) return account;
    const value = dom.nameInput.value.trim().slice(0, 16);
    return value || "Игрок";
  }

  function getRoomName() {
    return dom.roomNameInput.value.trim().slice(0, 24);
  }

  function rememberName() {
    const name = getName();
    state.playerName = name;
    if (!accountName()) safeSet("snake_name", name);
    return name;
  }

  function getSettings() {
    return {
      field: dom.fieldSize ? dom.fieldSize.value : "classic",
      shrink: dom.shrinkSpeed ? dom.shrinkSpeed.value : "normal",
      speed: dom.snakeSpeed ? dom.snakeSpeed.value : "normal",
      startLength: Number(dom.startLength ? dom.startLength.value : 4),
      targetWins: Number(dom.targetWins ? dom.targetWins.value : 3),
      mode: dom.gameMode ? dom.gameMode.value : "survival",
    };
  }

  function openCreatePanel() {
    sfx.ensure();
    sfx.click();
    showHomeError("");
    if (!state.wsOpen) {
      showHomeError("Сервер не подключён. Проверьте, что он запущен.");
      return;
    }
    if (!dom.createPanel) return;
    dom.createPanel.classList.remove("hidden");
    dom.createBtn.classList.add("hidden");
    dom.roomNameInput.focus();
  }

  function closeCreatePanel() {
    if (!dom.createPanel) return;
    dom.createPanel.classList.add("hidden");
    dom.createBtn.classList.remove("hidden");
    showHomeError("");
  }

  function createRoom() {
    sfx.ensure();
    sfx.click();
    showHomeError("");
    if (!state.wsOpen) {
      showHomeError("Сервер не подключён. Проверьте, что он запущен.");
      return;
    }
    const name = rememberName();
    send({
      type: "create",
      name,
      roomName: getRoomName(),
      settings: getSettings(),
      token: state.token,
    });
  }

  function joinRoom() {
    sfx.ensure();
    sfx.click();
    showHomeError("");
    if (!state.wsOpen) {
      showHomeError("Сервер не подключён. Проверьте, что он запущен.");
      return;
    }
    const code = dom.roomInput.value.trim().toUpperCase();
    if (code.length !== 4) {
      showHomeError("Код комнаты состоит из 4 символов.");
      return;
    }
    sendJoin(code);
  }

  function sendJoin(code) {
    dom.roomInput.value = code;
    dom.roomsList.querySelectorAll(".room-item").forEach((button) => {
      button.disabled = true;
    });
    const name = rememberName();
    send({ type: "join", room: code, name, token: state.token });
  }

  function joinRoomCode(code) {
    if (!code) return;
    sfx.ensure();
    sfx.click();
    showHomeError("");
    if (!state.wsOpen) {
      showHomeError("Сервер не подключён. Проверьте, что он запущен.");
      return;
    }
    sendJoin(code);
  }

  function handleMessage(message) {
    if (
      state.intentionalLeave &&
      message.type !== "left" &&
      message.type !== "pong" &&
      message.type !== "rooms"
    ) {
      return;
    }
    switch (message.type) {
      case "rooms":
        onRooms(message);
        break;
      case "joined":
        onJoined(message);
        break;
      case "lobby":
        onLobby(message);
        break;
      case "round_start":
        onRoundStart(message);
        break;
      case "snapshot":
        onSnapshot(message);
        break;
      case "round_over":
        onRoundOver(message);
        break;
      case "pong":
        onPong(message);
        break;
      case "left":
        onLeft(message);
        break;
      case "error":
        onError(message);
        break;
      default:
        break;
    }
  }

  function onRooms(message) {
    state.rooms = Array.isArray(message.rooms) ? message.rooms : [];
    renderRooms();
  }

  function roomStateLabel(room) {
    if (room.state === "playing") return "Идёт игра";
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
      empty.textContent = state.wsOpen
        ? "Пока нет открытых комнат — создайте первую."
        : "Ждём подключения к серверу…";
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
      item.title = room.joinable
        ? `Войти в комнату «${room.name}»`
        : `Комната «${room.name}»: ${label.toLowerCase()}`;
      item.addEventListener("click", () => joinRoomCode(room.code));

      const name = document.createElement("span");
      name.className = "room-item-name";
      name.textContent = room.name || "Комната";

      const meta = document.createElement("span");
      meta.className = "room-item-meta";
      const code = document.createElement("span");
      code.className = "room-item-code";
      code.textContent = room.code;
      const players = document.createElement("span");
      players.textContent = `${room.players}/${room.maxPlayers}`;
      meta.append(code, players);
      if (room.mode) {
        const mode = document.createElement("span");
        mode.className = "room-item-mode";
        mode.textContent = modeLabel(room.mode);
        meta.appendChild(mode);
      }
      if (room.state === "playing" && room.round) {
        const round = document.createElement("span");
        round.textContent = `РАУНД ${room.round}`;
        meta.appendChild(round);
      }

      const status = document.createElement("span");
      status.className = "room-item-state";
      status.textContent = label;

      item.append(name, meta, status);
      fragment.appendChild(item);
    }
    dom.roomsList.replaceChildren(fragment);
  }

  function onJoined(message) {
    state.room = message.room;
    state.roomName = message.name || "";
    state.playerId = message.playerId;
    state.stateName = message.state || "lobby";
    state.botPending = false;
    state.autoRoom = null;
    state.reconnectPending = false;
    state.reconnectAttempts = 0;
    safeSet("snake_room", state.room);
    setRoomUrl(state.room);
    hideDisconnect();
    showHomeError("");
    if (dom.createPanel) {
      dom.createPanel.classList.add("hidden");
      dom.createBtn.classList.remove("hidden");
    }
    updateServerStatus();
    updateButtons();
  }

  function syncLobbyMode() {
    const mode = state.lobby?.settings?.mode || state.lobby?.mode || "survival";
    if (dom.lobbyModeLabel) dom.lobbyModeLabel.textContent = modeLabel(mode);
    if (dom.lobbyMode) {
      if (dom.lobbyMode.value !== mode && document.activeElement !== dom.lobbyMode) {
        dom.lobbyMode.value = mode;
      }
      const editable =
        state.wsOpen &&
        (state.lobby?.state === "lobby" || state.lobby?.state === "results");
      dom.lobbyMode.disabled = !editable;
    }
  }

  function updateRoomMode() {
    if (!state.lobby || !state.wsOpen || !dom.lobbyMode) return;
    const mode = dom.lobbyMode.value;
    sfx.click();
    send({
      type: "update_settings",
      settings: { ...(state.lobby.settings || {}), mode },
    });
  }

  function onLobby(message) {
    state.lobby = message;
    state.stateName = message.state;
    state.botPending = false;
    if (message.name) state.roomName = message.name;
    if (message.settings && message.settings.field) {
      const sizes = { small: [36, 24], classic: [48, 32], large: [60, 40] };
      const size = sizes[message.settings.field] || sizes.classic;
      W = size[0];
      H = size[1];
    }
    syncLobbyMode();
    state.countdownValue = message.countdown || 0;
    const me = (message.players || []).find(
      (player) => player.id === message.you
    );
    if (me) {
      state.playerId = me.id;
      state.playerName = me.name;
      safeSet("snake_name", me.name);
    }

    if (message.state === "lobby") {
      hideCountdown();
      renderLobby();
      showScreen("lobby");
    } else if (message.state === "countdown") {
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
    } else if (message.state === "playing") {
      updateHud(true);
    }
    updateReadyButtons();
  }

  function onRoundStart(message) {
    state.round = message;
    if (Number.isFinite(message.width) && Number.isFinite(message.height)) {
      W = message.width;
      H = message.height;
    }
    state.stateName = "playing";
    state.result = null;
    state.latestSnapshot = null;
    state.snapshots = [];
    state.effects = [];
    state.floaters = [];
    state.myAlive = true;
    state.myDeathNotified = false;
    state.shakeUntil = 0;
    state.shakePower = 0;
    state.zoneFlashUntil = 0;
    state.scoreboardSig = "";
    hideToast();

    if (state.lobby) {
      const wins = new Map(
        (message.players || []).map((player) => [player.id, player.wins])
      );
      for (const player of state.lobby.players || []) {
        if (wins.has(player.id)) player.wins = wins.get(player.id);
      }
    }

    hideCountdown();
    hideDisconnect();
    showScreen("game");
    updateHud(true);
    showBanner(`РАУНД ${message.round}`);
    sfx.start();
  }

  function onSnapshot(message) {
    state.latestSnapshot = message;
    const now = performance.now();
    state.snapshots.push({ data: message, recvAt: now });
    pruneSnapshots(now);
    processEvents(message.events || []);

    if (state.screen !== "game" && state.stateName === "playing") {
      showScreen("game");
    }

    const mine = (message.snakes || []).find(
      (snake) => snake.id === state.playerId
    );
    if (mine) {
      if (mine.alive) {
        state.myAlive = true;
      } else if (state.myAlive) {
        notifyMyDeath();
      }
    }
    updateHud();
  }

  function onRoundOver(message) {
    state.result = message;
    state.stateName = "results";
    hideCountdown();
    hideToast();
    showScreen("result");
    renderResult();
    updateReadyButtons();

    const won = (message.winners || []).includes(state.playerId);
    if (message.matchOver && message.matchWinner) {
      if (message.matchWinner.id === state.playerId) sfx.win();
      else sfx.lose();
    } else if (won) {
      sfx.win();
    } else if (!message.draw) {
      sfx.lose();
    }
  }

  function onPong(message) {
    const sent = Number(message.t);
    if (!Number.isFinite(sent)) return;
    state.ping = Math.max(0, performance.now() - sent);
    updatePing(state.ping);
  }

  function onError(message) {
    const text = message.message || "Неизвестная ошибка.";
    if (state.botPending) {
      state.botPending = false;
      updateBotPanels();
    }
    if (state.reconnectPending && (state.room || state.autoRoom)) {
      state.reconnectPending = false;
      clearRoomAndHome(text);
      return;
    }
    if (state.screen === "home") {
      showHomeError(text);
      renderRooms();
    } else {
      toast(text);
    }
  }

  function onLeft(message) {
    if (
      message &&
      message.room &&
      state.room &&
      state.room !== message.room
    ) {
      return;
    }
    clearRoomState();
    showScreen("home");
    hideDisconnect();
    hideCountdown();
    updateServerStatus();
    updateButtons();
  }

  function notifyMyDeath() {
    if (state.myDeathNotified) return;
    if (state.stateName !== "playing") return;
    state.myDeathNotified = true;
    state.myAlive = false;
    toast("Вы выбыли. Наблюдаем за раундом.");
    sfx.death();
    state.shakeUntil = performance.now() + 360;
    state.shakePower = 0.55;
  }

  function pruneSnapshots(now) {
    const cutoff = now - SNAPSHOT_HISTORY_MS;
    while (state.snapshots.length && state.snapshots[0].recvAt < cutoff) {
      state.snapshots.shift();
    }
    if (state.snapshots.length > 60) {
      state.snapshots.splice(0, state.snapshots.length - 60);
    }
  }

  function scheduleReconnect() {
    if (state.reconnectTimer || state.intentionalLeave) return;
    const inRoom = Boolean(state.room || state.autoRoom);
    const delay = inRoom
      ? Math.min(1000 + state.reconnectAttempts * 350, 3000)
      : 2200;
    state.reconnectAttempts += 1;
    if (inRoom) {
      showDisconnect(true);
      setDisconnectText(
        `Переподключаемся к комнате… попытка ${state.reconnectAttempts}`
      );
    }
    state.reconnectTimer = setTimeout(() => {
      state.reconnectTimer = null;
      connectWS();
    }, delay);
  }

  function showDisconnect(show) {
    dom.disconnectOverlay.classList.toggle("hidden", !show);
  }

  function hideDisconnect() {
    dom.disconnectOverlay.classList.add("hidden");
  }

  function setDisconnectText(text) {
    dom.disconnectText.textContent = text;
  }

  function leaveRoom() {
    if (
      state.screen === "game" &&
      !window.confirm("Выйти из боя? Ваша змейка погибнет.")
    ) {
      return;
    }
    state.intentionalLeave = true;
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = null;
    if (state.wsOpen) send({ type: "leave" });
    clearRoomState();
    showScreen("home");
    hideDisconnect();
    hideCountdown();
    updateServerStatus();
    updateButtons();
    setTimeout(() => {
      state.intentionalLeave = false;
    }, 500);
  }

  function clearRoomState() {
    state.room = null;
    state.roomName = "";
    state.playerId = null;
    state.lobby = null;
    state.round = null;
    state.result = null;
    state.stateName = "home";
    state.autoRoom = null;
    state.reconnectPending = false;
    state.botPending = false;
    state.latestSnapshot = null;
    state.snapshots = [];
    state.effects = [];
    state.floaters = [];
    state.countdownValue = 0;
    state.myAlive = true;
    state.myDeathNotified = false;
    state.scoreboardSig = "";
    safeRemove("snake_room");
    clearRoomUrl();
    hideCountdown();
    updateServerStatus();
    updateButtons();
    updateBotPanels();
  }

  function clearRoomAndHome(message) {
    state.intentionalLeave = true;
    clearRoomState();
    showScreen("home");
    hideDisconnect();
    if (message) showHomeError(message);
    setTimeout(() => {
      state.intentionalLeave = false;
    }, 500);
  }

  function setRoomUrl(code) {
    try {
      const url = new URL(location.href);
      url.searchParams.set("room", code);
      history.replaceState(null, "", url);
    } catch {
      /* ignore */
    }
  }

  function clearRoomUrl() {
    try {
      const url = new URL(location.href);
      url.searchParams.delete("room");
      history.replaceState(
        null,
        "",
        `${url.pathname}${url.search}${url.hash}`
      );
    } catch {
      /* ignore */
    }
  }

  // ------------------------------------------------------------------
  // Экраны, лобби и результаты
  // ------------------------------------------------------------------
  function showScreen(name) {
    state.screen = name;
    dom.screenHome.classList.toggle("hidden", name !== "home");
    dom.screenLobby.classList.toggle("hidden", name !== "lobby");
    dom.screenResult.classList.toggle("hidden", name !== "result");
    dom.hud.classList.toggle("hidden", name !== "game");
    dom.dpad.classList.toggle(
      "hidden",
      !(name === "game" && state.isTouch)
    );
    if (name !== "game") {
      dom.roundBanner.classList.add("hidden");
      clearTimeout(state.bannerTimer);
    }
    if (name === "game") updateHud(true);
  }

  function showCountdown(value) {
    const number = Math.max(1, Math.ceil(Number(value) || 0));
    dom.countdownOverlay.classList.remove("hidden");
    dom.countdownKicker.textContent = "СТАРТ ЧЕРЕЗ";
    if (dom.countdownNumber.textContent !== String(number)) {
      dom.countdownNumber.textContent = String(number);
      dom.countdownNumber.style.animation = "none";
      void dom.countdownNumber.offsetWidth;
      dom.countdownNumber.style.animation = "";
      sfx.countdown();
    }
  }

  function hideCountdown() {
    dom.countdownOverlay.classList.add("hidden");
    state.countdownValue = 0;
  }

  function showBanner(text) {
    dom.roundBanner.textContent = text;
    dom.roundBanner.classList.remove("hidden");
    clearTimeout(state.bannerTimer);
    state.bannerTimer = setTimeout(() => {
      dom.roundBanner.classList.add("hidden");
    }, 1500);
  }

  function getMe() {
    if (!state.lobby) return null;
    return (
      (state.lobby.players || []).find(
        (player) => player.id === state.playerId
      ) || null
    );
  }

  function makeBadge(text, className) {
    const badge = document.createElement("span");
    badge.className = `badge ${className || ""}`.trim();
    badge.textContent = text;
    return badge;
  }

  function makeWinPips(wins) {
    const pips = document.createElement("span");
    pips.className = "win-pips";
    for (let index = 0; index < 3; index += 1) {
      const pip = document.createElement("i");
      if (index < wins) pip.className = "on";
      pips.appendChild(pip);
    }
    return pips;
  }

  // ------------------------------------------------------------------
  // Боты в лобби и между раундами
  // ------------------------------------------------------------------
  function botTypesText(types) {
    return (Array.isArray(types) ? types : [])
      .map((kind) => BOT_TYPE_LABELS[kind] || kind)
      .join(" + ");
  }

  function setupBotPanels() {
    document.querySelectorAll("[data-bot-panel]").forEach((root) => {
      root.innerHTML = `
        <div class="bot-panel-head">
          <span class="bot-panel-title">Боты</span>
          <span class="bot-panel-count" data-bot-count>0 / 3</span>
        </div>
        <div class="bot-list" data-bot-list></div>
        <div class="bot-form">
          <div class="bot-types" role="group" aria-label="Тип бота">
            <button type="button" class="bot-toggle" data-bot-type="roam" aria-pressed="false">Гуляющий</button>
            <button type="button" class="bot-toggle" data-bot-type="collect" aria-pressed="false">Собиратель</button>
            <button type="button" class="bot-toggle" data-bot-type="attack" aria-pressed="false">Нападающий</button>
          </div>
          <div class="bot-form-row">
            <select class="bot-select" data-bot-difficulty aria-label="Сложность бота">
              <option value="easy">Лёгкий</option>
              <option value="medium" selected>Средний</option>
              <option value="hard">Тяжёлый</option>
            </select>
            <button type="button" class="btn small primary" data-bot-add>Добавить бота</button>
          </div>
          <p class="bot-form-hint">Типы можно совмещать: например, собиратель + нападающий. Боты всегда готовы к раунду.</p>
        </div>
      `;
      const typeButtons = Array.from(root.querySelectorAll("[data-bot-type]"));
      const difficultySelect = root.querySelector("[data-bot-difficulty]");
      const addButton = root.querySelector("[data-bot-add]");
      const list = root.querySelector("[data-bot-list]");
      const count = root.querySelector("[data-bot-count]");
      const panel = {
        root,
        selected: new Set(),
        typeButtons,
        difficultySelect,
        addButton,
        list,
        count,
      };
      for (const button of typeButtons) {
        button.addEventListener("click", () => {
          const kind = button.dataset.botType;
          if (!kind) return;
          if (panel.selected.has(kind)) panel.selected.delete(kind);
          else panel.selected.add(kind);
          sfx.click();
          updateBotPanels();
        });
      }
      addButton.addEventListener("click", () => {
        if (state.botPending || !state.wsOpen) return;
        if (!panel.selected.size) {
          toast("Выберите хотя бы один тип бота.");
          return;
        }
        sfx.click();
        state.botPending = true;
        updateBotPanels();
        send({
          type: "add_bot",
          types: Array.from(panel.selected),
          difficulty: difficultySelect.value,
        });
      });
      botPanels.push(panel);
    });
  }

  function updateBotPanels() {
    const players = state.lobby?.players || [];
    const bots = players.filter((player) => player.isBot);
    const inRoom = Boolean(
      state.room &&
        state.lobby &&
        (state.lobby.state === "lobby" || state.lobby.state === "results")
    );
    const capacity = Math.max(0, 4 - players.length);
    const canEdit = inRoom && state.wsOpen;
    const canAdd = canEdit && capacity > 0 && !state.botPending;

    for (const panel of botPanels) {
      panel.count.textContent = `${bots.length} / 3`;

      const fragment = document.createDocumentFragment();
      if (!bots.length) {
        const empty = document.createElement("span");
        empty.className = "bot-list-empty";
        empty.textContent = "Ботов пока нет — только люди.";
        fragment.appendChild(empty);
      } else {
        for (const bot of bots) {
          const chip = document.createElement("span");
          chip.className = "bot-item";
          chip.style.setProperty("--player-color", bot.color);
          chip.title = [
            bot.name,
            botTypesText(bot.botTypes),
            BOT_DIFFICULTY_LABELS[bot.botDifficulty] || "",
          ]
            .filter(Boolean)
            .join(" · ");

          const dot = document.createElement("i");
          const text = document.createElement("span");
          text.className = "bot-item-name";
          text.textContent = `${bot.name} · ${
            BOT_DIFFICULTY_LABELS[bot.botDifficulty] || ""
          }`.trim();
          chip.append(dot, text);

          const remove = document.createElement("button");
          remove.type = "button";
          remove.className = "bot-remove";
          remove.textContent = "×";
          remove.title = `Убрать бота ${bot.name}`;
          remove.setAttribute("aria-label", `Убрать бота ${bot.name}`);
          remove.disabled = !canEdit || state.botPending;
          remove.addEventListener("click", () => {
            if (state.botPending || !state.wsOpen) return;
            state.botPending = true;
            updateBotPanels();
            send({ type: "remove_bot", botId: bot.id });
          });
          chip.appendChild(remove);
          fragment.appendChild(chip);
        }
      }
      panel.list.replaceChildren(fragment);

      for (const button of panel.typeButtons) {
        const on = panel.selected.has(button.dataset.botType);
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", on ? "true" : "false");
        button.disabled = !canEdit;
      }
      panel.difficultySelect.disabled = !canEdit;
      panel.addButton.disabled = !canAdd || !panel.selected.size;
    }
  }

  function renderLobby() {
    if (!state.lobby) return;
    dom.lobbyName.textContent = state.lobby.name || "Комната";
    dom.lobbyCode.textContent = state.lobby.room;
    if (dom.lobbyTarget) dom.lobbyTarget.textContent = state.lobby.targetWins || 3;
    syncLobbyMode();
    const players = state.lobby.players || [];
    const me = getMe();
    const fragment = document.createDocumentFragment();

    for (const player of players) {
      const card = document.createElement("div");
      card.className = "player-card";
      card.style.setProperty("--player-color", player.color);

      const avatar = document.createElement("div");
      avatar.className = "player-avatar";
      avatar.textContent = (Array.from(player.name)[0] || "?").toUpperCase();

      const content = document.createElement("div");
      content.style.minWidth = "0";
      const name = document.createElement("div");
      name.className = "player-name";
      name.textContent = player.name;
      const meta = document.createElement("div");
      meta.className = "player-meta";
      const isBot = Boolean(player.isBot);
      if (player.id === state.playerId) meta.appendChild(makeBadge("ВЫ", "you"));
      if (isBot) {
        meta.appendChild(makeBadge("БОТ", "bot"));
        meta.appendChild(
          makeBadge(
            BOT_DIFFICULTY_LABELS[player.botDifficulty] || "Средний",
            "difficulty"
          )
        );
      } else if (!player.connected) {
        meta.appendChild(makeBadge("НЕТ СВЯЗИ", "offline"));
      } else if (player.ready) {
        meta.appendChild(makeBadge("ГОТОВ", "ready"));
      }
      meta.appendChild(makeWinPips(player.wins || 0));
      content.append(name, meta);
      if (isBot) {
        const sub = document.createElement("div");
        sub.className = "player-sub";
        sub.textContent = botTypesText(player.botTypes);
        content.appendChild(sub);
      }
      card.append(avatar, content);
      fragment.appendChild(card);
    }

    for (let index = players.length; index < 4; index += 1) {
      const empty = document.createElement("div");
      empty.className = "player-card empty";
      empty.textContent = "Свободное место";
      fragment.appendChild(empty);
    }
    dom.lobbyPlayers.replaceChildren(fragment);

    const count = players.length;
    const allReady =
      count >= 2 && players.every((player) => player.ready && player.connected);
    if (state.lobby.state === "countdown") {
      dom.lobbyHint.textContent = `Все готовы. Старт через ${state.lobby.countdown || 1}…`;
    } else if (count < 2) {
      dom.lobbyHint.textContent =
        "Нужен ещё один игрок. Поделитесь кодом или ссылкой.";
    } else if (players.some((player) => !player.connected)) {
      dom.lobbyHint.textContent =
        "Один из игроков потерял связь. Ждём переподключения.";
    } else if (allReady) {
      dom.lobbyHint.textContent = "Все готовы — начинаем!";
    } else {
      dom.lobbyHint.textContent =
        "Когда все нажмут «Готов», отсчёт начнётся автоматически.";
    }
    updateBotPanels();
    updateReadyButtons();
  }

  function renderResult() {
    if (!state.result) return;
    const result = state.result;
    const players = state.lobby?.players || [];
    const me = getMe();
    const winner = result.matchOver
      ? result.matchWinner
      : result.winner || result.matchWinner;

    if (result.matchOver) {
      dom.resultKicker.textContent = "МАТЧ ЗАВЕРШЁН";
      dom.resultTitle.textContent = winner
        ? `Матч за ${winner.name}`
        : "Матч завершён";
    } else {
      dom.resultKicker.textContent = `РАУНД ${result.round} · ${formatDuration(
        result.duration
      )}`;
      if (result.draw) dom.resultTitle.textContent = "Ничья";
      else if (result.winner)
        dom.resultTitle.textContent = `Победил ${result.winner.name}`;
      else dom.resultTitle.textContent = "Раунд завершён";
    }

    const scores = players
      .slice()
      .sort((a, b) => (b.wins || 0) - (a.wins || 0))
      .map((player) => `${player.name} ${player.wins || 0}`)
      .join(" · ");
    const targetWins = result.targetWins || state.lobby?.targetWins || 3;
    const mode = result.mode || currentMode();
    const goal = `Первый до ${targetWins} побед. Режим: ${modeLabel(mode).toLowerCase()}.`;
    if (result.matchOver) {
      dom.resultSubtitle.textContent = scores
        ? `Счёт матча: ${scores}. ${goal}`
        : goal;
    } else if (result.draw) {
      dom.resultSubtitle.textContent = scores
        ? `Никто не получает победу. Счёт матча: ${scores}.`
        : "Никто не получает победу.";
    } else {
      dom.resultSubtitle.textContent = scores
        ? `Счёт матча: ${scores}. ${goal}`
        : goal;
    }

    const fragment = document.createDocumentFragment();
    (result.standings || []).forEach((row, index) => {
      const item = document.createElement("div");
      item.className = "result-row";
      if (
        (result.winners || []).includes(row.id) ||
        result.matchWinner?.id === row.id
      ) {
        item.classList.add("winner");
      }
      item.style.setProperty("--player-color", row.color);

      const place = document.createElement("div");
      place.className = "result-place";
      place.textContent = String(index + 1).padStart(2, "0");

      const name = document.createElement("div");
      name.className = "result-name";
      const dot = document.createElement("i");
      const label = document.createElement("span");
      label.textContent = row.name;
      name.append(dot, label);
      if (row.isBot) name.appendChild(makeBadge("БОТ", "bot"));

      const food = document.createElement("div");
      food.className = "result-food";
      food.textContent = `ЕДА ${row.food || 0}`;

      const wins = document.createElement("div");
      wins.className = "result-wins";
      wins.textContent = `ПОБЕД ${row.wins || 0}`;

      item.append(place, name, food, wins);
      fragment.appendChild(item);
    });
    dom.resultTable.replaceChildren(fragment);

    const allReady =
      players.length >= 2 &&
      players.every((player) => player.ready && player.connected);
    if (state.lobby?.state === "countdown") {
      dom.resultReadyNote.textContent = "Все готовы. Начинаем…";
    } else if (result.matchOver) {
      dom.resultReadyNote.textContent =
        "Новый матч начнётся, когда все игроки будут готовы.";
    } else if (allReady) {
      dom.resultReadyNote.textContent = "Все готовы — начинаем!";
    } else {
      dom.resultReadyNote.textContent =
        "Отметьте готовность, чтобы начать следующий раунд.";
    }

    dom.resultReady.textContent = me?.ready
      ? "Отменить готовность"
      : result.matchOver
      ? "Готов к новому матчу"
      : "Готов к следующему раунду";
    dom.resultReady.classList.toggle("primary", !me?.ready);
    dom.resultReady.classList.toggle("ghost", Boolean(me?.ready));
    dom.resultReady.disabled = !state.wsOpen;
    updateBotPanels();
  }

  function updateReadyButtons() {
    const me = getMe();
    const ready = Boolean(me?.ready);
    if (state.screen === "lobby") {
      dom.readyBtn.textContent = ready ? "Отменить готовность" : "Готов";
      dom.readyBtn.classList.toggle("primary", !ready);
      dom.readyBtn.classList.toggle("ghost", ready);
      dom.readyBtn.disabled = !state.wsOpen;
    }
    if (state.screen === "result" && state.result) {
      dom.resultReady.textContent = ready
        ? "Отменить готовность"
        : state.result.matchOver
        ? "Готов к новому матчу"
        : "Готов к следующему раунду";
      dom.resultReady.classList.toggle("primary", !ready);
      dom.resultReady.classList.toggle("ghost", ready);
      dom.resultReady.disabled = !state.wsOpen;
    }
  }

  function updateHud(force = false) {
    if (state.screen !== "game") return;
    const now = performance.now();
    if (!force && now - state.lastHudAt < 75) return;
    state.lastHudAt = now;

    const snapshot = state.latestSnapshot;
    const roundNumber =
      state.round?.round || state.lobby?.roundNumber || 1;
    const roomLabel =
      state.roomName && state.roomName !== "Комната"
        ? state.roomName
        : state.room || state.roomName || "—";
    const targetWins =
      state.round?.targetWins || state.lobby?.targetWins || 3;
    const mode = snapshot?.mode || currentMode();
    setText(dom.hudRoom, `КОМНАТА ${roomLabel}`);
    if (dom.hudRoom.title !== (state.roomName || roomLabel)) {
      dom.hudRoom.title = state.roomName || roomLabel;
    }
    setText(
      dom.hudRound,
      `РАУНД ${roundNumber} · ДО ${targetWins} · ${modeLabel(mode).toUpperCase()}`
    );

    if (snapshot?.zone) {
      const warning = Boolean(snapshot.zone.warning);
      dom.zoneWarning.classList.toggle("hidden", !warning);
      if (mode === "classic") {
        setText(dom.hudZone, "ЗОНА СТАТИЧНА");
      } else if (warning) {
        setText(dom.hudZone, "СЖАТИЕ СЕЙЧАС");
      } else if (snapshot.zone.nextShrinkIn != null) {
        setText(
          dom.hudZone,
          `СЖАТИЕ ЧЕРЕЗ ${formatClock(snapshot.zone.nextShrinkIn)}`
        );
      } else {
        setText(dom.hudZone, "ЗОНА НА МИНИМУМЕ");
      }
    } else {
      dom.zoneWarning.classList.add("hidden");
      setText(dom.hudZone, "ОЖИДАНИЕ СТАРТА");
    }

    const winsById = new Map();
    for (const player of state.round?.players || []) {
      winsById.set(player.id, player.wins || 0);
    }
    for (const player of state.lobby?.players || []) {
      winsById.set(player.id, player.wins || 0);
    }

    const rows = (snapshot?.snakes || [])
      .slice()
      .sort((a, b) => {
        if (a.alive !== b.alive) return a.alive ? -1 : 1;
        if ((b.food || 0) !== (a.food || 0)) return (b.food || 0) - (a.food || 0);
        return a.name.localeCompare(b.name);
      });
    const signature = rows
      .map(
        (snake) =>
          `${snake.id}:${snake.alive ? 1 : 0}:${snake.food || 0}:${
            winsById.get(snake.id) || 0
          }:${snake.color}:${snake.name}`
      )
      .join("|");
    if (signature !== state.scoreboardSig) {
      state.scoreboardSig = signature;
      const fragment = document.createDocumentFragment();
      for (const snake of rows) {
        const row = document.createElement("div");
        row.className = "score-row";
        if (!snake.alive) row.classList.add("dead");
        if (snake.id === state.playerId) row.classList.add("me");
        if (snake.isBot) row.classList.add("bot");
        row.style.setProperty("--player-color", snake.color);

        const dot = document.createElement("span");
        dot.className = "score-dot";
        const name = document.createElement("span");
        name.className = "score-name";
        name.textContent = snake.name;
        const food = document.createElement("span");
        food.className = "score-food";
        food.textContent = `×${snake.food || 0}`;
        food.title = "Съедено еды";
        const wins = document.createElement("span");
        wins.className = "score-wins";
        wins.textContent = `★${winsById.get(snake.id) || 0}`;
        wins.title = "Победы в раундах";
        row.append(dot, name, food, wins);
        fragment.appendChild(row);
      }
      dom.scoreboard.replaceChildren(fragment);
    }
  }

  async function copyRoomLink() {
    if (!state.room) return;
    const link = `${location.origin}${basePath()}?room=${state.room}`;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(link);
      } else {
        const area = document.createElement("textarea");
        area.value = link;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      toast("Ссылка на комнату скопирована.");
    } catch {
      toast(link);
    }
  }

  // ------------------------------------------------------------------
  // Canvas: отрисовка, интерполяция и эффекты
  // ------------------------------------------------------------------
  const DIRS = {
    up: [0, -1],
    down: [0, 1],
    left: [-1, 0],
    right: [1, 0],
  };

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
    const view = state.view || {
      width: window.innerWidth,
      height: window.innerHeight,
      dpr: 1,
    };
    const game = state.screen === "game";
    const top = game ? (view.width < 640 ? 62 : 78) : 24;
    const left = game && view.width >= 1000 ? 235 : 18;
    const right = 18;
    const bottom = 24;
    const availableW = Math.max(120, view.width - left - right);
    const availableH = Math.max(120, view.height - top - bottom);
    const cell = Math.max(4, Math.min(availableW / W, availableH / H));
    return {
      width: view.width,
      height: view.height,
      cell,
      ox: left + (availableW - W * cell) / 2,
      oy: top + (availableH - H * cell) / 2,
    };
  }

  function cellPoint(layout, x, y) {
    return [
      layout.ox + (x + 0.5) * layout.cell,
      layout.oy + (y + 0.5) * layout.cell,
    ];
  }

  function roundRect(ctx, x, y, width, height, radius) {
    const r = Math.min(radius, width / 2, height / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.quadraticCurveTo(x + width, y, x + width, y + r);
    ctx.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
    ctx.quadraticCurveTo(x, y + height, x, y + height - r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function drawBackdrop(ctx, layout) {
    const { width, height } = layout;
    const key = `${width}x${height}`;
    let backdrop = state.backdrop;
    if (!backdrop || backdrop.key !== key) {
      const base = ctx.createLinearGradient(0, 0, width, height);
      base.addColorStop(0, "#03080d");
      base.addColorStop(0.52, "#07131b");
      base.addColorStop(1, "#040a10");

      const glow = ctx.createRadialGradient(
        width * 0.18,
        height * 0.12,
        0,
        width * 0.18,
        height * 0.12,
        Math.max(width, height) * 0.7
      );
      glow.addColorStop(0, "rgba(94,231,255,0.12)");
      glow.addColorStop(0.5, "rgba(94,231,255,0.025)");
      glow.addColorStop(1, "rgba(94,231,255,0)");

      const pinkGlow = ctx.createRadialGradient(
        width * 0.88,
        height * 0.82,
        0,
        width * 0.88,
        height * 0.82,
        Math.max(width, height) * 0.55
      );
      pinkGlow.addColorStop(0, "rgba(255,94,138,0.07)");
      pinkGlow.addColorStop(1, "rgba(255,94,138,0)");

      backdrop = { key, base, glow, pinkGlow };
      state.backdrop = backdrop;
    }
    ctx.fillStyle = backdrop.base;
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = backdrop.glow;
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = backdrop.pinkGlow;
    ctx.fillRect(0, 0, width, height);
  }

  function drawArenaBase(ctx, layout) {
    const x = layout.ox;
    const y = layout.oy;
    const width = W * layout.cell;
    const height = H * layout.cell;

    ctx.save();
    ctx.fillStyle = "rgba(2,8,12,0.6)";
    ctx.fillRect(x, y, width, height);

    ctx.strokeStyle = "rgba(94,231,255,0.045)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let column = 1; column < W; column += 1) {
      const px = x + column * layout.cell;
      ctx.moveTo(px, y);
      ctx.lineTo(px, y + height);
    }
    for (let row = 1; row < H; row += 1) {
      const py = y + row * layout.cell;
      ctx.moveTo(x, py);
      ctx.lineTo(x + width, py);
    }
    ctx.stroke();

    ctx.strokeStyle = "rgba(94,231,255,0.2)";
    ctx.lineWidth = 1.5;
    ctx.shadowColor = "rgba(94,231,255,0.3)";
    ctx.shadowBlur = 12;
    ctx.strokeRect(x, y, width, height);
    ctx.restore();
  }

  function drawIdle(ctx, layout) {
    ctx.save();
    ctx.globalAlpha = 0.62;
    drawArenaBase(ctx, layout);
    ctx.globalAlpha = 1;

    const time = state.idleTime;
    for (let index = 0; index < 2; index += 1) {
      ctx.beginPath();
      for (let step = 0; step <= 70; step += 1) {
        const gx = 6 + (36 * step) / 70;
        const gy =
          16 +
          Math.sin(step * 0.23 + time * 0.6 + index * 2.1) * 4.8 +
          index * 5;
        const [px, py] = cellPoint(layout, gx, gy);
        if (step === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = rgba(COLORS[index], 0.055);
      ctx.lineWidth = layout.cell * 0.9;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.stroke();
    }

    const spots = [
      [12, 9],
      [35, 12],
      [22, 23],
      [41, 25],
      [7, 24],
      [30, 27],
    ];
    spots.forEach(([x, y], index) => {
      const [px, py] = cellPoint(layout, x, y);
      const pulse = 0.5 + 0.5 * Math.sin(time * 2.4 + index * 1.7);
      const color = ["#a7ff5e", "#5ee7ff", "#ffb85e"][index % 3];
      ctx.save();
      ctx.shadowColor = color;
      ctx.shadowBlur = layout.cell * 0.9;
      ctx.fillStyle = rgba(color, 0.36 + pulse * 0.24);
      ctx.beginPath();
      ctx.arc(px, py, layout.cell * (0.16 + pulse * 0.05), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    });
    ctx.restore();
  }

  function drawGame(ctx, layout, now) {
    const pair = getRenderPair(now);
    const snapshot = pair.b || pair.a;
    if (!snapshot) {
      drawIdle(ctx, layout);
      return;
    }

    const remaining = Math.max(0, state.shakeUntil - now);
    let shakeX = 0;
    let shakeY = 0;
    if (remaining > 0) {
      const power = state.shakePower * layout.cell * (remaining / 360);
      shakeX = (Math.random() * 2 - 1) * power;
      shakeY = (Math.random() * 2 - 1) * power;
    }

    ctx.save();
    ctx.translate(shakeX, shakeY);
    drawArenaBase(ctx, layout);
    drawZoneShade(ctx, layout, snapshot.zone);
    drawFood(ctx, layout, snapshot.foods || [], now);
    drawSnakes(ctx, layout, pair, now);
    drawZoneBorder(ctx, layout, snapshot.zone, now);
    ctx.restore();
  }

  function drawZoneShade(ctx, layout, zone) {
    if (!zone) return;
    const cell = layout.cell;
    const x0 = layout.ox + zone.x0 * cell;
    const y0 = layout.oy + zone.y0 * cell;
    const x1 = layout.ox + (zone.x1 + 1) * cell;
    const y1 = layout.oy + (zone.y1 + 1) * cell;
    const left = layout.ox;
    const top = layout.oy;
    const right = layout.ox + W * cell;
    const bottom = layout.oy + H * cell;
    ctx.save();
    ctx.fillStyle = "rgba(255,50,80,0.06)";
    ctx.fillRect(left, top, right - left, y0 - top);
    ctx.fillRect(left, y1, right - left, bottom - y1);
    ctx.fillRect(left, y0, x0 - left, y1 - y0);
    ctx.fillRect(x1, y0, right - x1, y1 - y0);
    ctx.restore();
  }

  function drawFood(ctx, layout, foods, now) {
    const time = now / 1000;
    foods.forEach(([x, y], index) => {
      const [px, py] = cellPoint(layout, x, y);
      const color = ["#a7ff5e", "#5ee7ff", "#ffb85e"][index % 3];
      const pulse = 0.5 + 0.5 * Math.sin(time * 3.2 + index * 1.9);
      ctx.save();
      ctx.shadowColor = color;
      ctx.shadowBlur = layout.cell * 1.1;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(px, py, layout.cell * (0.18 + pulse * 0.045), 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.fillStyle = "rgba(255,255,255,0.82)";
      ctx.beginPath();
      ctx.arc(
        px - layout.cell * 0.04,
        py - layout.cell * 0.04,
        layout.cell * 0.055,
        0,
        Math.PI * 2
      );
      ctx.fill();
      ctx.restore();
    });
  }

  function getRenderPair(now) {
    const snaps = state.snapshots;
    if (!snaps.length) return { a: null, b: null, t: 0 };
    const target = now - INTERP_DELAY;
    let nextIndex = -1;
    for (let index = 0; index < snaps.length; index += 1) {
      if (snaps[index].recvAt >= target) {
        nextIndex = index;
        break;
      }
    }
    if (nextIndex <= 0) {
      const first = snaps[0].data;
      return { a: first, b: first, t: 0 };
    }
    if (nextIndex === -1) {
      const last = snaps[snaps.length - 1].data;
      return { a: last, b: last, t: 0 };
    }
    const a = snaps[nextIndex - 1];
    const b = snaps[nextIndex];
    const span = Math.max(1, b.recvAt - a.recvAt);
    return {
      a: a.data,
      b: b.data,
      t: clamp((target - a.recvAt) / span, 0, 1),
    };
  }

  function interpolateCells(a, b, t) {
    if (!a || !a.length) return b ? b.map((cell) => [cell[0], cell[1]]) : [];
    if (!b || !b.length) return [];
    const result = [];
    const length = Math.max(a.length, b.length);
    for (let index = 0; index < length; index += 1) {
      if (index < a.length && index < b.length) {
        result.push([
          a[index][0] + (b[index][0] - a[index][0]) * t,
          a[index][1] + (b[index][1] - a[index][1]) * t,
        ]);
      } else if (index < b.length) {
        result.push([b[index][0], b[index][1]]);
      } else {
        result.push([a[index][0], a[index][1]]);
      }
    }
    return result;
  }

  function drawSnakes(ctx, layout, pair, now) {
    const aMap = new Map((pair.a?.snakes || []).map((s) => [s.id, s]));
    const bMap = new Map((pair.b?.snakes || []).map((s) => [s.id, s]));
    const ids = new Set([...aMap.keys(), ...bMap.keys()]);
    const snakes = [];
    for (const id of ids) {
      const a = aMap.get(id);
      const b = bMap.get(id);
      const alive = b ? b.alive : a?.alive;
      if (!alive) continue;
      const cells = interpolateCells(a?.cells, b?.cells, pair.t);
      if (!cells.length) continue;
      snakes.push({ snake: b || a, cells });
    }
    snakes.sort((first, second) => {
      const firstMe = first.snake.id === state.playerId ? 1 : 0;
      const secondMe = second.snake.id === state.playerId ? 1 : 0;
      return firstMe - secondMe;
    });
    for (const item of snakes) {
      drawSnake(ctx, layout, item.snake, item.cells, now);
    }
  }

  function drawSnake(ctx, layout, snake, cells, now) {
    const points = cells.map(([x, y]) => cellPoint(layout, x, y));
    if (!points.length) return;
    const cell = layout.cell;
    const isMe = snake.id === state.playerId;

    ctx.save();
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    const trace = () => {
      ctx.beginPath();
      ctx.moveTo(points[points.length - 1][0], points[points.length - 1][1]);
      for (let index = points.length - 2; index >= 0; index -= 1) {
        ctx.lineTo(points[index][0], points[index][1]);
      }
    };

    ctx.strokeStyle = rgba(snake.color, 0.16);
    ctx.lineWidth = cell * 1.16;
    ctx.shadowColor = snake.color;
    ctx.shadowBlur = cell * 1.2;
    trace();
    ctx.stroke();

    ctx.shadowBlur = 0;
    ctx.strokeStyle = "rgba(1,6,9,0.9)";
    ctx.lineWidth = cell * 0.84;
    trace();
    ctx.stroke();

    ctx.strokeStyle = snake.color;
    ctx.lineWidth = cell * 0.62;
    trace();
    ctx.stroke();

    ctx.globalAlpha = 0.18;
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = Math.max(1, cell * 0.1);
    trace();
    ctx.stroke();
    ctx.globalAlpha = 1;

    for (let index = 2; index < points.length; index += 3) {
      ctx.fillStyle = "rgba(255,255,255,0.13)";
      ctx.beginPath();
      ctx.arc(points[index][0], points[index][1], cell * 0.07, 0, Math.PI * 2);
      ctx.fill();
    }

    const [hx, hy] = points[0];
    const fallback =
      points.length > 1
        ? [
            points[0][0] - points[1][0],
            points[0][1] - points[1][1],
          ]
        : [1, 0];
    const fallbackLength = Math.hypot(fallback[0], fallback[1]) || 1;
    // Направление головы берём из интерполированной геометрии: так глаза и
    // метка не «прыгают» на 90° в момент, когда сервер уже прислал поворот,
    // а тело клиента ещё плавно доезжает до угла.
    const movingLength = Math.hypot(points[0][0] - points[1][0], points[0][1] - points[1][1]);
    const dir = movingLength > 0.01
      ? [(points[0][0] - points[1][0]) / movingLength, (points[0][1] - points[1][1]) / movingLength]
      : (DIRS[snake.dir] || [
          fallback[0] / fallbackLength,
          fallback[1] / fallbackLength,
        ]);
    const sideX = -dir[1];
    const sideY = dir[0];

    if (isMe) {
      ctx.strokeStyle = "rgba(255,255,255,0.72)";
      ctx.lineWidth = Math.max(1.2, cell * 0.08);
      ctx.beginPath();
      ctx.arc(hx, hy, cell * 0.59, 0, Math.PI * 2);
      ctx.stroke();
    }

    ctx.fillStyle = snake.color;
    ctx.strokeStyle = "rgba(1,6,9,0.92)";
    ctx.lineWidth = Math.max(1.2, cell * 0.1);
    ctx.shadowColor = snake.color;
    ctx.shadowBlur = cell * 0.7;
    ctx.beginPath();
    ctx.arc(hx, hy, cell * 0.46, 0, Math.PI * 2);
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.stroke();

    const eyeForward = cell * 0.12;
    const eyeSide = cell * 0.18;
    const eyeRadius = Math.max(1.2, cell * 0.095);
    for (const sign of [-1, 1]) {
      const ex = hx + dir[0] * eyeForward + sideX * eyeSide * sign;
      const ey = hy + dir[1] * eyeForward + sideY * eyeSide * sign;
      ctx.fillStyle = "#f4fdff";
      ctx.beginPath();
      ctx.arc(ex, ey, eyeRadius, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#071017";
      ctx.beginPath();
      ctx.arc(
        ex + dir[0] * eyeRadius * 0.35,
        ey + dir[1] * eyeRadius * 0.35,
        Math.max(0.8, eyeRadius * 0.48),
        0,
        Math.PI * 2
      );
      ctx.fill();
    }

    drawNameLabel(ctx, layout, snake, hx, hy, isMe, now);
    ctx.restore();
  }

  function drawNameLabel(ctx, layout, snake, hx, hy, isMe, now) {
    const cell = layout.cell;
    let text = snake.name;
    if (Array.from(text).length > 12) {
      text = Array.from(text).slice(0, 11).join("") + "…";
    }
    const fontSize = Math.max(9, Math.min(13, cell * 0.62));
    ctx.font = `700 ${fontSize}px ${state.fontFamily}`;
    const width = ctx.measureText(text).width;
    const height = fontSize + 7;
    const x = hx - width / 2 - 5;
    const y = hy - cell * 0.78 - height;
    ctx.save();
    ctx.globalAlpha = 0.9;
    ctx.fillStyle = "rgba(2,8,12,0.78)";
    ctx.strokeStyle = rgba(snake.color, isMe ? 0.6 : 0.32);
    ctx.lineWidth = 1;
    roundRect(ctx, x, y, width + 10, height, 6);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = isMe ? "#ffffff" : snake.color;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, hx, y + height / 2 + 0.5);
    ctx.restore();
  }

  function drawZoneBorder(ctx, layout, zone, now) {
    if (!zone) return;
    const cell = layout.cell;
    const x = layout.ox + zone.x0 * cell;
    const y = layout.oy + zone.y0 * cell;
    const width = (zone.x1 - zone.x0 + 1) * cell;
    const height = (zone.y1 - zone.y0 + 1) * cell;
    const warning = Boolean(zone.warning);
    const flash = now < state.zoneFlashUntil;
    const color = warning || flash ? "#ff5e8a" : "#5ee7ff";
    ctx.save();
    ctx.strokeStyle = rgba(color, warning || flash ? 0.85 : 0.36);
    ctx.lineWidth = warning || flash ? 2.5 : 1.4;
    ctx.shadowColor = color;
    ctx.shadowBlur = warning || flash ? 18 : 8;
    ctx.strokeRect(x, y, width, height);
    ctx.restore();
  }

  function processEvents(events) {
    for (const event of events) {
      if (event.type === "eat") {
        spawnBurst(event.x, event.y, event.color || "#a7ff5e", 8, 0.9);
        if (event.id === state.playerId) sfx.eat();
        addFloater(event.x, event.y, event.color || "#a7ff5e", "+1");
      } else if (event.type === "death") {
        const cells =
          Array.isArray(event.cells) && event.cells.length
            ? event.cells
            : [[event.x, event.y]];
        const step = Math.max(1, Math.ceil(cells.length / 14));
        for (let index = 0; index < cells.length; index += step) {
          spawnBurst(
            cells[index][0],
            cells[index][1],
            event.color || "#ff5e8a",
            2,
            1.15
          );
        }
        if (event.id === state.playerId) {
          notifyMyDeath();
        } else {
          sfx.death(true);
        }
      } else if (event.type === "shrink") {
        state.zoneFlashUntil = performance.now() + 900;
        sfx.shrink();
      }
    }
  }

  function addFloater(x, y, color, text) {
    state.floaters.push({
      x,
      y,
      color,
      text,
      life: 0.85,
      maxLife: 0.85,
    });
    if (state.floaters.length > 24) state.floaters.shift();
  }

  function spawnBurst(x, y, color, count, power = 1) {
    if (state.effects.length > 420) return;
    for (let index = 0; index < count; index += 1) {
      const angle = Math.random() * Math.PI * 2;
      const speed = (0.4 + Math.random() * 2.2) * power;
      const life = 0.38 + Math.random() * 0.75;
      state.effects.push({
        x,
        y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 0.35,
        life,
        maxLife: life,
        size: 0.035 + Math.random() * 0.11,
        color,
      });
    }
  }

  function updateEffects(dt) {
    for (const particle of state.effects) {
      particle.x += particle.vx * dt;
      particle.y += particle.vy * dt;
      particle.vy += 1.7 * dt;
      particle.vx *= 0.985;
      particle.life -= dt;
    }
    state.effects = state.effects.filter((particle) => particle.life > 0);
    for (const floater of state.floaters) {
      floater.y -= 0.75 * dt;
      floater.life -= dt;
    }
    state.floaters = state.floaters.filter((floater) => floater.life > 0);
  }

  function drawEffects(ctx, layout, now) {
    if (state.screen !== "game" && state.screen !== "result") return;
    for (const particle of state.effects) {
      const alpha = clamp(particle.life / particle.maxLife, 0, 1);
      const [px, py] = cellPoint(layout, particle.x, particle.y);
      ctx.fillStyle = rgba(particle.color, alpha * 0.82);
      ctx.beginPath();
      ctx.arc(px, py, layout.cell * particle.size, 0, Math.PI * 2);
      ctx.fill();
    }
    for (const floater of state.floaters) {
      const alpha = clamp(floater.life / floater.maxLife, 0, 1);
      const [px, py] = cellPoint(layout, floater.x, floater.y);
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.fillStyle = floater.color;
      ctx.font = `800 ${Math.max(10, layout.cell * 0.72)}px ${state.fontFamily}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(floater.text, px, py - layout.cell * 0.4);
      ctx.restore();
    }
  }

  // ------------------------------------------------------------------
  // Ввод и запуск
  // ------------------------------------------------------------------
  const KEY_DIRS = {
    arrowup: "up",
    arrowdown: "down",
    arrowleft: "left",
    arrowright: "right",
    w: "up",
    s: "down",
    a: "left",
    d: "right",
    ц: "up",
    ы: "down",
    ф: "left",
    в: "right",
  };

  function getMySnake() {
    return (
      (state.latestSnapshot?.snakes || []).find(
        (snake) => snake.id === state.playerId
      ) || null
    );
  }

  function sendTurn(direction) {
    if (state.screen !== "game" || !state.wsOpen) return;
    const mine = getMySnake();
    if (mine && !mine.alive) return;
    state.inputSeq += 1;
    send({
      type: "turn",
      dir: direction,
      seq: state.inputSeq,
    });
  }

  function toggleReady() {
    if (!state.wsOpen || !state.lobby) return;
    const me = getMe();
    sfx.click();
    send({ type: "ready", ready: !(me?.ready) });
  }

  function toggleSound() {
    state.sound = !state.sound;
    safeSet("snake_sound", state.sound ? "on" : "off");
    dom.soundBtn.textContent = state.sound ? "🔊" : "🔇";
    dom.soundBtn.title = state.sound ? "Выключить звук" : "Включить звук";
    if (state.sound) {
      sfx.ensure();
      sfx.click();
    }
  }

  function onKeyDown(event) {
    const tag = (event.target?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea") {
      if (event.key === "Enter" && state.screen === "home") {
        event.preventDefault();
        if (dom.roomInput.value.trim().length === 4) joinRoom();
        else createRoom();
      }
      return;
    }

    if (state.screen === "game") {
      const direction = KEY_DIRS[event.key.toLowerCase()];
      if (direction) {
        event.preventDefault();
        if (!event.repeat) sendTurn(direction);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        leaveRoom();
        return;
      }
    }

    if (state.screen === "home" && event.key === "Enter") {
      event.preventDefault();
      if (dom.roomInput.value.trim().length === 4) joinRoom();
      else createRoom();
      return;
    }

    if (
      (state.screen === "lobby" || state.screen === "result") &&
      event.key === "Enter" &&
      tag !== "button"
    ) {
      event.preventDefault();
      toggleReady();
      return;
    }

    if (
      (state.screen === "lobby" || state.screen === "result") &&
      event.key === "Escape"
    ) {
      event.preventDefault();
      leaveRoom();
    }
  }

  let touchStart = null;

  function onPointerDown(event) {
    if (state.screen !== "game") return;
    sfx.ensure();
    touchStart = {
      x: event.clientX,
      y: event.clientY,
      pointerId: event.pointerId,
    };
    try {
      dom.canvas.setPointerCapture(event.pointerId);
    } catch {
      /* ignore */
    }
  }

  function onPointerUp(event) {
    if (!touchStart || touchStart.pointerId !== event.pointerId) return;
    const dx = event.clientX - touchStart.x;
    const dy = event.clientY - touchStart.y;
    touchStart = null;
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 18) return;
    if (Math.abs(dx) > Math.abs(dy)) {
      sendTurn(dx > 0 ? "right" : "left");
    } else {
      sendTurn(dy > 0 ? "down" : "up");
    }
  }

  function onPointerCancel() {
    touchStart = null;
  }

  function drawFrame(now) {
    const ctx = state.ctx;
    if (!ctx || !state.view) return;
    ctx.setTransform(
      state.view.dpr,
      0,
      0,
      state.view.dpr,
      0,
      0
    );
    ctx.clearRect(0, 0, state.view.width, state.view.height);
    drawBackdrop(ctx, {
      width: state.view.width,
      height: state.view.height,
    });
    const layout = computeLayout();
    if (
      (state.screen === "game" || state.screen === "result") &&
      state.latestSnapshot
    ) {
      drawGame(ctx, layout, now);
    } else {
      drawIdle(ctx, layout);
    }
    drawEffects(ctx, layout, now);
  }

  function loop(now) {
    const dt = Math.min(
      0.05,
      Math.max(0, (now - state.lastFrame) / 1000)
    );
    state.lastFrame = now;
    state.idleTime += dt;
    updateEffects(dt);
    drawFrame(now);
    requestAnimationFrame(loop);
  }

  function init() {
    state.ctx = dom.canvas.getContext("2d");
    state.fontFamily = getComputedStyle(document.body).fontFamily || state.fontFamily;
    state.playerName = accountName() || safeGet("snake_name") || "";
    dom.nameInput.value = state.playerName;
    dom.soundBtn.textContent = state.sound ? "🔊" : "🔇";
    dom.soundBtn.title = state.sound ? "Выключить звук" : "Включить звук";

    const params = new URLSearchParams(location.search);
    const urlRoom = (params.get("room") || "")
      .trim()
      .toUpperCase()
      .slice(0, 4);
    const savedRoom = safeGet("snake_room") || "";
    if (urlRoom) dom.roomInput.value = urlRoom;

    if (
      savedRoom.length === 4 &&
      state.playerName &&
      (!urlRoom || urlRoom === savedRoom)
    ) {
      state.autoRoom = savedRoom;
      dom.roomInput.value = savedRoom;
      showDisconnect(true);
      setDisconnectText("Возвращаемся в комнату…");
    } else if (savedRoom && urlRoom && savedRoom !== urlRoom) {
      safeRemove("snake_room");
    } else if (savedRoom && !state.playerName && !urlRoom) {
      dom.roomInput.value = savedRoom;
    }

    if (location.protocol === "file:") {
      showHomeError(
        "Откройте игру через сервер: python3 server.py, затем http://localhost:27413"
      );
    }

    dom.createBtn.addEventListener("click", openCreatePanel);
    dom.createConfirm.addEventListener("click", createRoom);
    dom.createCancel.addEventListener("click", closeCreatePanel);
    if (dom.lobbyMode) {
      dom.lobbyMode.addEventListener("change", updateRoomMode);
    }
    dom.joinBtn.addEventListener("click", joinRoom);
    dom.nameInput.addEventListener("input", () => {
      showHomeError("");
    });
    dom.nameInput.addEventListener("change", () => {
      const name = getName();
      state.playerName = name;
      safeSet("snake_name", name);
    });
    dom.roomInput.addEventListener("input", () => {
      const clean = dom.roomInput.value
        .replace(/[^a-zA-Z0-9]/g, "")
        .toUpperCase()
        .slice(0, 4);
      dom.roomInput.value = clean;
      showHomeError("");
    });
    dom.roomNameInput.addEventListener("input", () => {
      showHomeError("");
    });
    dom.roomNameInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") createRoom();
    });
    dom.readyBtn.addEventListener("click", toggleReady);
    dom.resultReady.addEventListener("click", toggleReady);
    dom.copyLink.addEventListener("click", copyRoomLink);
    dom.hudLeave.addEventListener("click", leaveRoom);
    dom.lobbyLeave.addEventListener("click", leaveRoom);
    dom.resultLeave.addEventListener("click", leaveRoom);
    dom.disconnectLeave.addEventListener("click", leaveRoom);
    dom.soundBtn.addEventListener("click", toggleSound);

    dom.canvas.addEventListener("pointerdown", onPointerDown);
    dom.canvas.addEventListener("pointerup", onPointerUp);
    dom.canvas.addEventListener("pointercancel", onPointerCancel);
    dom.canvas.addEventListener("pointerleave", onPointerCancel);

    dom.dpad.querySelectorAll("[data-dir]").forEach((button) => {
      button.addEventListener("pointerdown", (event) => {
        event.preventDefault();
        event.stopPropagation();
        sfx.ensure();
        sendTurn(button.dataset.dir);
      });
    });

    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", resizeCanvas);
    window.addEventListener("orientationchange", () => {
      setTimeout(resizeCanvas, 120);
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) state.lastFrame = performance.now();
    });
    document.addEventListener(
      "pointerdown",
      () => sfx.ensure(),
      { once: true }
    );
    document.addEventListener(
      "keydown",
      () => sfx.ensure(),
      { once: true }
    );

    setupBotPanels();
    showScreen("home");
    updateServerStatus();
    updateButtons();
    updateBotPanels();
    resizeCanvas();
    connectWS();
    requestAnimationFrame(loop);
  }

  init();
})();
