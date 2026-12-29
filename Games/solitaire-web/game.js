/* Косынка (Klondike) — игровая логика и отрисовка. Без зависимостей. */
(() => {
  'use strict';

  const SUITS = ['♠', '♥', '♦', '♣'];
  const RANK_LABELS = { 1: 'A', 11: 'J', 12: 'Q', 13: 'K' };
  const isRed = suit => suit === '♥' || suit === '♦';
  const $ = id => document.getElementById(id);

  // ------------------------------------------------------------------ DOM
  const board = $('board');
  const slotStock = $('slotStock');
  const slotWaste = $('slotWaste');
  const slotFoundations = Array.from(board.querySelectorAll('[data-foundation]'));
  const slotTableau = Array.from(board.querySelectorAll('[data-tableau]'));
  const highlightEl = $('highlight');
  const stockCount = $('stockCount');
  const movesVal = $('movesVal');
  const timeVal = $('timeVal');
  const undoBtn = $('undoBtn');
  const dealBtn = $('dealBtn');
  const newBtn = $('newBtn');
  const winOverlay = $('winOverlay');
  const winMoves = $('winMoves');
  const winTime = $('winTime');
  const winNewBtn = $('winNewBtn');
  const winCloseBtn = $('winCloseBtn');
  const confetti = $('confetti');

  // ------------------------------------------------------------ состояние
  const state = {
    stock: [],
    waste: [],
    tableau: [[], [], [], [], [], [], []],
    foundations: { '♠': [], '♥': [], '♦': [], '♣': [] },
    moves: 0,
    drawCount: 1,
    undo: [],
    finished: false,
    finishedAt: 0,
    startTime: Date.now(),
    gameId: 0,
    dealing: false,
  };

  const SAVE_KEY = 'solitaire_save_v1';
  const SAVE_VERSION = 1;
  const MAX_UNDO = 300;
  const account = window.GamesAccount;

  function storageGet(key) {
    if (account) return account.storageGet(key);
    try { return localStorage.getItem(key); } catch (_) { return null; }
  }
  function storageSet(key, value) {
    if (account) { account.storageSet(key, value); return; }
    try { localStorage.setItem(key, value); } catch (_) { /* localStorage может быть недоступен */ }
  }

  const cardEls = new Map(); // id карты -> DOM-элемент
  let L = null;              // текущая раскладка (пиксели)
  let drag = null;           // активное перетаскивание
  let lastClick = null;      // для определения двойного клика
  let dealTimer = 0;
  let winTimer = 0;

  // -------------------------------------------------------------- раскладка
  function computeLayout() {
    const W = Math.max(board.clientWidth, 200);
    const H = Math.max(board.clientHeight, 200);
    const margin = Math.max(8, Math.round(W * 0.015));
    const availW = W - 2 * margin;
    const baseW = Math.min(availW, 1010);

    let cw = baseW / 7.55;
    let gap = (baseW - 7 * cw) / 6;
    let ch = cw * 1.42;

    const gapVBase = Math.max(12, ch * 0.18);
    const maxCh = (H - 2 * margin - gapVBase) / 3.15;
    if (ch > maxCh) {
      ch = Math.max(36, maxCh);
      cw = ch / 1.42;
      gap = Math.min(gap, cw * 0.18);
    }

    const gapV = Math.max(10, ch * 0.18);
    const totalW = 7 * cw + 6 * gap;
    const left = (W - totalW) / 2;
    const colX = [];
    for (let i = 0; i < 7; i++) colX.push(left + i * (cw + gap));

    const topY = margin;
    const tableY = topY + ch + gapV;

    return {
      W, H, cw, ch, gap, colX, topY, tableY,
      stock: { x: colX[0], y: topY },
      waste: { x: colX[1], y: topY },
      foundations: [0, 1, 2, 3].map(i => ({ x: colX[3 + i], y: topY })),
      tableau: [0, 1, 2, 3, 4, 5, 6].map(i => ({ x: colX[i], y: tableY })),
    };
  }

  function positionEl(el, x, y) {
    el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  }

  function applySlots() {
    board.style.setProperty('--cw', L.cw + 'px');
    board.style.setProperty('--ch', L.ch + 'px');
    positionEl(slotStock, L.stock.x, L.stock.y);
    positionEl(slotWaste, L.waste.x, L.waste.y);
    slotFoundations.forEach((el, i) => positionEl(el, L.foundations[i].x, L.foundations[i].y));
    slotTableau.forEach((el, i) => positionEl(el, L.tableau[i].x, L.tableau[i].y));
  }

  // Вертикальные смещения карт в столбце (с поджатием, если столбец длинный)
  function pileOffsets(pile, layout) {
    const n = pile.length;
    if (n === 0) return [];
    if (n === 1) return [0];
    const l = layout || L;
    const avail = Math.max(l.ch * 0.9, l.H - l.tableY - l.ch - 12);
    let closed = 0;
    for (let i = 0; i < n - 1; i++) if (!pile[i].up) closed++;
    const opened = (n - 1) - closed;
    let stepClosed = l.ch * 0.13;
    let stepOpen = l.ch * 0.24;
    const total = closed * stepClosed + opened * stepOpen;
    if (total > avail) {
      const k = avail / total;
      stepClosed *= k;
      stepOpen *= k;
    }
    const offsets = [0];
    for (let i = 1; i < n; i++) {
      offsets.push(offsets[i - 1] + (pile[i - 1].up ? stepOpen : stepClosed));
    }
    return offsets;
  }

  const visibleWasteCount = () => Math.min(state.drawCount, state.waste.length);

  // ------------------------------------------------------------- отрисовка
  function placeCard(card, x, y, z) {
    const el = cardEls.get(card.id);
    el.classList.remove('hidden-card');
    el.classList.toggle('down', !card.up);
    el.style.zIndex = String(z);
    el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  }

  function hideCard(card) {
    cardEls.get(card.id).classList.add('hidden-card');
  }

  function render() {
    L = computeLayout();
    applySlots();

    let z = 10;

    // колода
    for (const card of state.stock) {
      placeCard(card, L.stock.x, L.stock.y, z++);
    }

    // сброс (веером до трёх карт)
    const shown = visibleWasteCount();
    const wStart = state.waste.length - shown;
    state.waste.forEach((card, i) => {
      if (i < wStart) { hideCard(card); return; }
      const j = i - wStart;
      placeCard(card, L.waste.x + j * L.cw * 0.26, L.waste.y, z++);
    });

    // дома
    SUITS.forEach((suit, si) => {
      const pos = L.foundations[si];
      for (const card of state.foundations[suit]) {
        placeCard(card, pos.x, pos.y, z++);
      }
    });

    // столбцы
    state.tableau.forEach((pile, col) => {
      const pos = L.tableau[col];
      const offsets = pileOffsets(pile, L);
      pile.forEach((card, i) => {
        placeCard(card, pos.x, pos.y + offsets[i], 10 + col * 40 + i);
      });
    });

    // индикаторы колоды
    slotStock.classList.toggle('recycle', state.stock.length === 0);
    stockCount.textContent = state.stock.length ? String(state.stock.length) : '';

    undoBtn.disabled = state.undo.length === 0;
    dealBtn.textContent = 'Раздача: по ' + state.drawCount;
  }

  // ------------------------------------------------------------ попадания
  function pointFromEvent(e) {
    const r = board.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  function inRect(px, py, x, y, w, h) {
    return px >= x && px <= x + w && py >= y && py <= y + h;
  }

  // Что находится под точкой (px, py) в координатах поля
  function hitTest(px, py) {
    // столбцы — сверху вниз по стопке
    for (let col = 0; col < 7; col++) {
      const pile = state.tableau[col];
      if (!pile.length) continue;
      const pos = L.tableau[col];
      if (px < pos.x || px > pos.x + L.cw) continue;
      const offsets = pileOffsets(pile, L);
      for (let i = pile.length - 1; i >= 0; i--) {
        const y = pos.y + offsets[i];
        if (py >= y && py <= y + L.ch) {
          return { kind: 'tableau', col, index: i, card: pile[i] };
        }
      }
    }

    // дома — только верхняя карта
    for (let i = 0; i < 4; i++) {
      const suit = SUITS[i];
      const pile = state.foundations[suit];
      if (!pile.length) continue;
      const pos = L.foundations[i];
      if (inRect(px, py, pos.x, pos.y, L.cw, L.ch)) {
        return { kind: 'foundation', suit, card: pile[pile.length - 1] };
      }
    }

    // сброс
    if (state.waste.length) {
      const shown = visibleWasteCount();
      const start = state.waste.length - shown;
      for (let j = shown - 1; j >= 0; j--) {
        const x = L.waste.x + j * L.cw * 0.26;
        if (inRect(px, py, x, L.waste.y, L.cw, L.ch)) {
          return { kind: 'waste', index: start + j, card: state.waste[start + j] };
        }
      }
    }

    // колода
    if (inRect(px, py, L.stock.x, L.stock.y, L.cw, L.ch)) return { kind: 'stock' };

    return null;
  }

  // --------------------------------------------------------------- правила
  function canStack(card, target) {
    return card.rank === target.rank - 1 && isRed(card.suit) !== isRed(target.suit);
  }

  function canFoundation(card, suit) {
    return card.suit === suit && card.rank === state.foundations[suit].length + 1;
  }

  function flipTop(col) {
    const pile = state.tableau[col];
    if (pile.length && !pile[pile.length - 1].up) pile[pile.length - 1].up = true;
  }

  function getSrcCards(src) {
    if (src.kind === 'waste') {
      return state.waste.length ? [state.waste[state.waste.length - 1]] : null;
    }
    if (src.kind === 'foundation') {
      const pile = state.foundations[src.suit];
      return pile.length ? [pile[pile.length - 1]] : null;
    }
    if (src.kind === 'tableau') {
      const pile = state.tableau[src.col];
      return src.index < pile.length ? pile.slice(src.index) : null;
    }
    return null;
  }

  function pushUndo() {
    state.undo.push(JSON.stringify({
      stock: state.stock,
      waste: state.waste,
      tableau: state.tableau,
      foundations: state.foundations,
      moves: state.moves,
    }));
    if (state.undo.length > MAX_UNDO) state.undo.shift();
  }

  function applyMove(src, dst) {
    const cards = getSrcCards(src);
    if (!cards || !cards.length) return false;
    pushUndo();

    if (src.kind === 'waste') {
      state.waste.pop();
    } else if (src.kind === 'foundation') {
      state.foundations[src.suit].pop();
    } else if (src.kind === 'tableau') {
      state.tableau[src.col] = state.tableau[src.col].slice(0, src.index);
      flipTop(src.col);
    }

    if (dst.kind === 'foundation') {
      state.foundations[dst.suit].push(cards[0]);
    } else {
      state.tableau[dst.col].push(...cards);
    }

    state.moves++;
    render();
    updateHud();
    checkWin();
    saveState();
    return true;
  }

  // Автоматический ход в дом: верхняя карта сброса или столбца — в свой дом
  function tryAutoFoundation(hit) {
    if (!hit) return false;
    let src = null;
    let card = null;
    if (hit.kind === 'waste') {
      if (hit.index !== state.waste.length - 1) return false;
      card = hit.card;
      src = { kind: 'waste' };
    } else if (hit.kind === 'tableau') {
      const pile = state.tableau[hit.col];
      if (hit.index !== pile.length - 1 || !pile[hit.index].up) return false;
      card = hit.card;
      src = { kind: 'tableau', col: hit.col, index: hit.index };
    } else {
      return false;
    }
    for (const suit of SUITS) {
      if (canFoundation(card, suit)) return applyMove(src, { kind: 'foundation', suit });
    }
    return false;
  }

  function drawFromStock() {
    if (state.finished || state.dealing) return;
    if (!state.stock.length) {
      if (!state.waste.length) return;
      pushUndo();
      while (state.waste.length) {
        const card = state.waste.pop();
        card.up = false;
        state.stock.push(card);
      }
      state.moves++;
      render();
      updateHud();
      saveState();
      return;
    }
    pushUndo();
    const n = Math.min(state.drawCount, state.stock.length);
    for (let i = 0; i < n; i++) {
      const card = state.stock.pop();
      card.up = true;
      state.waste.push(card);
    }
    state.moves++;
    render();
    updateHud();
    saveState();
  }

  function toggleDraw() {
    state.drawCount = state.drawCount === 1 ? 3 : 1;
    dealBtn.textContent = 'Раздача: по ' + state.drawCount;
    saveState();
    if (state.dealing) return;
    render();
  }

  function undo() {
    if (!state.undo.length || state.dealing) return;
    const snap = JSON.parse(state.undo.pop());
    state.stock = snap.stock;
    state.waste = snap.waste;
    state.tableau = snap.tableau;
    state.foundations = snap.foundations;
    state.moves = snap.moves;

    if (state.finished) {
      state.finished = false;
      if (state.finishedAt) {
        state.startTime += Date.now() - state.finishedAt;
        state.finishedAt = 0;
      }
    }
    clearTimeout(winTimer);
    hideWin();
    drag = null;
    lastClick = null;
    hideHighlight();
    render();
    updateHud();
    saveState();
  }

  // ------------------------------------------------------------ таймер/UI
  function elapsedMs() {
    const now = state.finished && state.finishedAt ? state.finishedAt : Date.now();
    return Math.max(0, now - state.startTime);
  }

  function formatTime(ms) {
    const total = Math.floor(ms / 1000);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }

  function updateHud() {
    movesVal.textContent = String(state.moves);
    timeVal.textContent = formatTime(elapsedMs());
  }

  // ---------------------------------------------------------------- победа
  function checkWin() {
    if (!SUITS.every(suit => state.foundations[suit].length === 13)) return;
    state.finished = true;
    state.finishedAt = Date.now();
    updateHud();
    saveState();
    const gameId = state.gameId;
    clearTimeout(winTimer);
    winTimer = setTimeout(() => {
      if (state.finished && state.gameId === gameId) showWin();
    }, 450);
  }

  function buildConfetti() {
    confetti.innerHTML = '';
    const colors = ['#ffd54f', '#ffffff', '#ff8a80', '#a5d6a7', '#81d4fa'];
    const glyphs = ['♠', '♥', '♦', '♣', '✦'];
    for (let i = 0; i < 36; i++) {
      const span = document.createElement('span');
      span.textContent = glyphs[Math.floor(Math.random() * glyphs.length)];
      span.style.left = (Math.random() * 100) + 'vw';
      span.style.fontSize = (16 + Math.random() * 26) + 'px';
      span.style.color = colors[Math.floor(Math.random() * colors.length)];
      span.style.animationDuration = (2.6 + Math.random() * 2.2) + 's';
      span.style.animationDelay = (Math.random() * 1.4) + 's';
      confetti.appendChild(span);
    }
  }

  function showWin() {
    winMoves.textContent = String(state.moves);
    winTime.textContent = formatTime(elapsedMs());
    buildConfetti();
    winOverlay.classList.remove('hidden');
    winOverlay.setAttribute('aria-hidden', 'false');
  }

  function hideWin() {
    winOverlay.classList.add('hidden');
    winOverlay.setAttribute('aria-hidden', 'true');
    confetti.innerHTML = '';
  }

  // ------------------------------------------------------------ новая игра
  const DEAL_BASE_MS = 40;
  const DEAL_STEP_MS = 13;
  const DEAL_MS = 1150;

  function newGame() {
    clearTimeout(winTimer);
    clearTimeout(dealTimer);
    hideWin();

    const deck = [];
    for (const suit of SUITS) {
      for (let rank = 1; rank <= 13; rank++) {
        deck.push({ id: suit + rank, suit, rank, up: false });
      }
    }
    for (let i = deck.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [deck[i], deck[j]] = [deck[j], deck[i]];
    }

    state.tableau = [[], [], [], [], [], [], []];
    for (let col = 0; col < 7; col++) {
      for (let row = 0; row <= col; row++) {
        const card = deck.pop();
        card.up = row === col;
        state.tableau[col].push(card);
      }
    }
    state.stock = deck;
    state.waste = [];
    state.foundations = { '♠': [], '♥': [], '♦': [], '♣': [] };
    state.moves = 0;
    state.undo = [];
    state.finished = false;
    state.finishedAt = 0;
    state.startTime = Date.now();
    state.gameId++;
    state.dealing = false;

    drag = null;
    lastClick = null;
    hideHighlight();

    updateHud();
    saveState();
    dealAnimation();
  }

  // ------------------------------------------------------- сохранение
  function serializeCard(card) {
    return { id: card.id, suit: card.suit, rank: card.rank, up: !!card.up };
  }

  function serializePile(pile) {
    return pile.map(serializeCard);
  }

  function saveState() {
    try {
      const data = {
        v: SAVE_VERSION,
        state: {
          stock: serializePile(state.stock),
          waste: serializePile(state.waste),
          tableau: state.tableau.map(serializePile),
          foundations: Object.fromEntries(SUITS.map(suit => [suit, serializePile(state.foundations[suit])])),
          moves: state.moves,
          drawCount: state.drawCount,
          undo: state.undo.slice(),
          finished: !!state.finished,
          finishedAt: state.finishedAt || 0,
          startTime: state.startTime,
          gameId: state.gameId || 0,
        },
      };
      storageSet(SAVE_KEY, JSON.stringify(data));
      if (account) account.queueGameSave('solitaire');
    } catch (_) { /* localStorage может быть недоступен */ }
  }

  function parseCard(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const { id, suit, rank, up } = raw;
    if (typeof suit !== 'string' || SUITS.indexOf(suit) === -1) return null;
    if (!Number.isInteger(rank) || rank < 1 || rank > 13) return null;
    if (id !== suit + rank) return null;
    if (typeof up !== 'boolean') return null;
    return { id, suit, rank, up };
  }

  function parsePile(raw) {
    if (!Array.isArray(raw)) return null;
    const pile = [];
    for (const item of raw) {
      const card = parseCard(item);
      if (!card) return null;
      pile.push(card);
    }
    return pile;
  }

  function parseBoard(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const stock = parsePile(raw.stock);
    const waste = parsePile(raw.waste);
    if (!stock || !waste) return null;
    if (!Array.isArray(raw.tableau) || raw.tableau.length !== 7) return null;
    const tableau = [];
    for (const p of raw.tableau) {
      const pile = parsePile(p);
      if (!pile) return null;
      tableau.push(pile);
    }
    if (!raw.foundations || typeof raw.foundations !== 'object') return null;
    const foundations = {};
    for (const suit of SUITS) {
      const pile = parsePile(raw.foundations[suit]);
      if (!pile) return null;
      if (pile.some(card => card.suit !== suit)) return null;
      foundations[suit] = pile;
    }
    const seen = new Set();
    const all = stock.concat(waste, ...tableau, ...SUITS.map(suit => foundations[suit]));
    if (all.length !== 52) return null;
    for (const card of all) {
      if (seen.has(card.id)) return null;
      seen.add(card.id);
    }
    return { stock, waste, tableau, foundations };
  }

  function parseSnapshot(str) {
    let raw;
    try { raw = JSON.parse(str); } catch (_) { return null; }
    if (!raw || typeof raw !== 'object') return null;
    const board = parseBoard(raw);
    if (!board) return null;
    if (!Number.isInteger(raw.moves) || raw.moves < 0) return null;
    return JSON.stringify({
      stock: board.stock,
      waste: board.waste,
      tableau: board.tableau,
      foundations: board.foundations,
      moves: raw.moves,
    });
  }

  function loadState() {
    let raw;
    try {
      const text = storageGet(SAVE_KEY);
      if (!text) return false;
      raw = JSON.parse(text);
    } catch (_) { return false; }
    if (!raw || typeof raw !== 'object' || raw.v !== SAVE_VERSION) return false;
    const s = raw.state;
    if (!s || typeof s !== 'object') return false;
    const board = parseBoard(s);
    if (!board) return false;
    if (!Number.isInteger(s.moves) || s.moves < 0) return false;
    if (s.drawCount !== 1 && s.drawCount !== 3) return false;
    if (!Number.isFinite(s.startTime) || s.startTime <= 0) return false;
    if (!Number.isFinite(s.finishedAt) || s.finishedAt < 0) return false;
    if (typeof s.finished !== 'boolean') return false;
    const gameId = Number.isInteger(s.gameId) && s.gameId >= 0 ? s.gameId : 0;
    const finished = s.finished;
    if (finished) {
      if (!(s.finishedAt >= s.startTime)) return false;
      if (!SUITS.every(suit => board.foundations[suit].length === 13)) return false;
    }
    const undo = [];
    if (Array.isArray(s.undo)) {
      for (const item of s.undo) {
        if (typeof item !== 'string') continue;
        const snap = parseSnapshot(item);
        if (snap) undo.push(snap);
      }
      if (undo.length > MAX_UNDO) undo.splice(0, undo.length - MAX_UNDO);
    }

    state.stock = board.stock;
    state.waste = board.waste;
    state.tableau = board.tableau;
    state.foundations = board.foundations;
    state.moves = s.moves;
    state.drawCount = s.drawCount;
    state.undo = undo;
    state.finished = finished;
    state.finishedAt = finished ? s.finishedAt : 0;
    state.startTime = s.startTime;
    state.gameId = gameId;
    state.dealing = false;
    return true;
  }

  // Анимация раздачи: все карты лежат на колоде и по очереди ложатся в столбцы
  function dealAnimation() {
    clearTimeout(dealTimer);
    L = computeLayout();
    applySlots();

    for (const el of cardEls.values()) {
      el.classList.add('instant');
      el.classList.remove('dragging', 'hidden-card');
      el.classList.add('down');
      el.style.removeProperty('--delay');
      el.style.zIndex = '5';
      el.style.transform = `translate3d(${L.stock.x}px, ${L.stock.y}px, 0)`;
    }
    void board.offsetWidth; // принудительно применяем стартовые позиции

    let k = 0;
    for (let col = 0; col < 7; col++) {
      for (let row = 0; row <= col; row++) {
        const el = cardEls.get(state.tableau[col][row].id);
        el.style.setProperty('--delay', (DEAL_BASE_MS + k * DEAL_STEP_MS) + 'ms');
        k++;
      }
    }

    for (const el of cardEls.values()) el.classList.remove('instant');

    state.dealing = true;
    render();

    dealTimer = setTimeout(() => {
      for (const el of cardEls.values()) el.style.removeProperty('--delay');
      state.dealing = false;
      updateHud();
    }, DEAL_MS);
  }

  function instantRender() {
    for (const el of cardEls.values()) el.classList.add('instant');
    render();
    void board.offsetWidth;
    for (const el of cardEls.values()) el.classList.remove('instant');
  }

  // -------------------------------------------------------- создание карт
  function createCardEl(card) {
    const el = document.createElement('div');
    el.className = 'card ' + (isRed(card.suit) ? 'red' : 'black') + ' down';
    el.dataset.id = card.id;
    const label = RANK_LABELS[card.rank] || String(card.rank);
    el.innerHTML =
      '<div class="inner">' +
        '<div class="face front">' +
          '<div class="corner tl"><span class="r">' + label + '</span><span class="s">' + card.suit + '</span></div>' +
          '<div class="pip">' + card.suit + '</div>' +
          '<div class="corner br"><span class="r">' + label + '</span><span class="s">' + card.suit + '</span></div>' +
        '</div>' +
        '<div class="face back"></div>' +
      '</div>';
    return el;
  }

  function buildCards() {
    for (const suit of SUITS) {
      for (let rank = 1; rank <= 13; rank++) {
        const card = { id: suit + rank, suit, rank };
        const el = createCardEl(card);
        cardEls.set(card.id, el);
        board.insertBefore(el, highlightEl);
      }
    }
  }

  // ------------------------------------------------------------ подсветка
  function updateHighlight(target) {
    if (!target) { hideHighlight(); return; }
    let x;
    let y;
    if (target.kind === 'foundation') {
      const pos = L.foundations[SUITS.indexOf(target.suit)];
      x = pos.x;
      y = pos.y;
    } else {
      const pos = L.tableau[target.col];
      const pile = state.tableau[target.col];
      const offsets = pileOffsets(pile, L);
      x = pos.x;
      y = pos.y + (pile.length ? offsets[pile.length - 1] : 0);
    }
    highlightEl.style.transform = `translate3d(${x - 4}px, ${y - 4}px, 0)`;
    highlightEl.style.width = (L.cw + 8) + 'px';
    highlightEl.style.height = (L.ch + 8) + 'px';
    highlightEl.classList.remove('hidden-hl');
  }

  function hideHighlight() {
    highlightEl.classList.add('hidden-hl');
  }

  // Куда можно положить перетаскиваемую стопку
  function findDrop(px, py) {
    if (!drag) return null;
    const cards = drag.cards;
    const src = drag.src;

    // дома
    for (let i = 0; i < 4; i++) {
      const pos = L.foundations[i];
      if (px >= pos.x - 6 && px <= pos.x + L.cw + 6 && py >= pos.y - 6 && py <= pos.y + L.ch + 6) {
        const suit = SUITS[i];
        if (cards.length === 1 && canFoundation(cards[0], suit) &&
            !(src.kind === 'foundation' && src.suit === suit)) {
          return { kind: 'foundation', suit };
        }
      }
    }

    // столбцы (зона захватывает и половину промежутка между столбцами)
    for (let col = 0; col < 7; col++) {
      const pos = L.tableau[col];
      if (px >= pos.x - L.gap / 2 && px <= pos.x + L.cw + L.gap / 2 && py >= L.tableY - 4) {
        if (src.kind === 'tableau' && src.col === col) continue;
        const pile = state.tableau[col];
        if (pile.length) {
          if (canStack(cards[0], pile[pile.length - 1])) return { kind: 'tableau', col };
        } else if (cards[0].rank === 13) {
          return { kind: 'tableau', col };
        }
      }
    }
    return null;
  }

  function positionDrag() {
    const step = L.ch * 0.24;
    drag.cards.forEach((card, i) => {
      const el = cardEls.get(card.id);
      el.style.transform =
        `translate3d(${drag.curX}px, ${drag.curY + i * step}px, 0) scale(1.035)`;
    });
  }

  // ------------------------------------------------------ мышь / касания
  function onPointerDown(e) {
    if (state.finished || state.dealing) return;
    if (e.button !== 0) return;

    const { x: px, y: py } = pointFromEvent(e);
    const hit = hitTest(px, py);
    if (!hit) { lastClick = null; return; }

    if (hit.kind === 'stock') {
      lastClick = null;
      drawFromStock();
      return;
    }

    // определяем, что именно берём
    let src = null;
    let cards = null;
    let rx = 0;
    let ry = 0;

    if (hit.kind === 'waste') {
      if (hit.index !== state.waste.length - 1) return;
      const j = visibleWasteCount() - 1;
      src = { kind: 'waste' };
      cards = [hit.card];
      rx = L.waste.x + j * L.cw * 0.26;
      ry = L.waste.y;
    } else if (hit.kind === 'foundation') {
      src = { kind: 'foundation', suit: hit.suit };
      cards = [hit.card];
      const pos = L.foundations[SUITS.indexOf(hit.suit)];
      rx = pos.x;
      ry = pos.y;
    } else {
      if (!hit.card.up) { lastClick = null; return; }
      src = { kind: 'tableau', col: hit.col, index: hit.index };
      cards = state.tableau[hit.col].slice(hit.index);
      const pos = L.tableau[hit.col];
      const offsets = pileOffsets(state.tableau[hit.col], L);
      rx = pos.x;
      ry = pos.y + offsets[hit.index];
    }

    // двойной клик — автоматически в дом
    const now = performance.now();
    if (lastClick && lastClick.id === hit.card.id && now - lastClick.time < 340) {
      lastClick = null;
      if (tryAutoFoundation(hit)) return;
    } else {
      lastClick = { id: hit.card.id, time: now };
    }

    drag = {
      pointerId: e.pointerId,
      src,
      cards,
      grabX: px - rx,
      grabY: py - ry,
      curX: rx,
      curY: ry,
      startX: px,
      startY: py,
    };
    try { board.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }

    cards.forEach((card, i) => {
      const el = cardEls.get(card.id);
      el.classList.remove('hidden-card');
      el.classList.add('dragging');
      el.style.zIndex = String(2000 + i);
    });
    positionDrag();
    updateHighlight(findDrop(px, py));
    e.preventDefault();
  }

  function onPointerMove(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    const { x, y } = pointFromEvent(e);
    drag.curX = x - drag.grabX;
    drag.curY = y - drag.grabY;
    positionDrag();
    updateHighlight(findDrop(x, y));
    e.preventDefault();
  }

  function onPointerUp(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    const { x, y } = pointFromEvent(e);
    const d = drag;
    const target = findDrop(x, y);
    drag = null;

    d.cards.forEach(card => cardEls.get(card.id).classList.remove('dragging'));
    hideHighlight();
    try { board.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }

    const moved = Math.hypot(x - d.startX, y - d.startY);
    if (target) {
      lastClick = null;
      applyMove(d.src, target);
    } else {
      if (moved > 6) lastClick = null;
      render();
    }
  }

  function onPointerCancel(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    const d = drag;
    drag = null;
    d.cards.forEach(card => cardEls.get(card.id).classList.remove('dragging'));
    hideHighlight();
    render();
  }

  function onContextMenu(e) {
    e.preventDefault();
    if (state.finished || state.dealing || drag) return;
    const { x, y } = pointFromEvent(e);
    const hit = hitTest(x, y);
    if (hit) {
      lastClick = null;
      tryAutoFoundation(hit);
    }
  }

  // ------------------------------------------------------- клавиатура/кнопки
  function onKeyDown(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.code === 'KeyN') {
      e.preventDefault();
      if (!e.repeat) newGame();
    } else if (e.code === 'KeyU') {
      e.preventDefault();
      if (!e.repeat) undo();
    } else if (e.code === 'Escape') {
      if (!winOverlay.classList.contains('hidden')) hideWin();
    }
  }

  // -------------------------------------------------------------- запуск
  function init() {
    if (account) account.registerGameSync('solitaire', [SAVE_KEY]);
    buildCards();

    newBtn.addEventListener('click', newGame);
    winNewBtn.addEventListener('click', newGame);
    winCloseBtn.addEventListener('click', hideWin);
    undoBtn.addEventListener('click', undo);
    dealBtn.addEventListener('click', toggleDraw);

    board.addEventListener('pointerdown', onPointerDown);
    board.addEventListener('pointermove', onPointerMove);
    board.addEventListener('pointerup', onPointerUp);
    board.addEventListener('pointercancel', onPointerCancel);
    board.addEventListener('contextmenu', onContextMenu);
    board.addEventListener('dragstart', e => e.preventDefault());
    window.addEventListener('keydown', onKeyDown);

    let resizeRaf = 0;
    const scheduleResize = () => {
      if (resizeRaf) cancelAnimationFrame(resizeRaf);
      resizeRaf = requestAnimationFrame(() => {
        resizeRaf = 0;
        if (drag) return;
        instantRender();
      });
    };
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(scheduleResize).observe(board);
    }
    window.addEventListener('resize', scheduleResize);
    window.addEventListener('orientationchange', scheduleResize);

    if (loadState()) {
      instantRender();
      updateHud();
      if (state.finished) showWin();
    } else {
      newGame();
    }
    setInterval(updateHud, 250);
  }

  // Доступ для автотестов: включается только внешним флагом window.__SOLITAIRE_TEST__
  if (window.__SOLITAIRE_TEST__) {
    window.__solitaire = {
      state, cardEls, render, newGame, undo, drawFromStock, toggleDraw,
      applyMove, tryAutoFoundation, checkWin, showWin, hideWin,
      hitTest, computeLayout, layout: () => L,
    };
  }

  init();
})();
