/* Автономные проверки шахматного движка без сторонних библиотек. */
(function () {
  'use strict';

  const E = window.ChessEngine;
  const out = document.getElementById('out');
  const results = { passed: 0, failed: 0, checks: [], done: false };
  window.chessTestResults = results;

  function check(name, condition, detail) {
    const ok = Boolean(condition);
    if (ok) results.passed++;
    else results.failed++;
    results.checks.push({ name, ok, detail: detail || '' });
    return ok;
  }

  function equal(name, actual, expected) {
    const a = JSON.stringify(actual);
    const b = JSON.stringify(expected);
    return check(name, a === b, a === b ? '' : 'получено ' + a + ', ожидалось ' + b);
  }

  function parseFen(fen) {
    const [placement, turn, castling, ep] = fen.split(' ');
    const board = new Array(64).fill(null);
    let i = 0;
    for (const ch of placement) {
      if (ch === '/') continue;
      if (/[1-8]/.test(ch)) {
        i += Number(ch);
        continue;
      }
      board[i++] = ch;
    }
    const state = {
      board,
      turn,
      castling: {
        wK: castling.includes('K'),
        wQ: castling.includes('Q'),
        bK: castling.includes('k'),
        bQ: castling.includes('q'),
      },
      ep: ep === '-' ? null : (ep.charCodeAt(0) - 97) + (8 - Number(ep[1])) * 8,
      halfmove: 0,
      fullmove: 1,
      history: [],
    };
    state.history = [E.positionKey(state)];
    return state;
  }

  function perft(state, depth) {
    const moves = E.generateLegalMoves(state);
    if (depth === 1) return moves.length;
    let total = 0;
    for (const move of moves) {
      total += perft(E.applyMove(state, move), depth - 1);
    }
    return total;
  }

  function find(state, from, to, promotion) {
    const moves = E.generateLegalMoves(state).filter((move) =>
      move.from === from && move.to === to &&
      (!promotion || move.promotion === promotion));
    if (!moves.length) {
      throw new Error('Ход не найден: ' + E.sqName(from) + '-' + E.sqName(to));
    }
    return moves[0];
  }

  function play(state, from, to, promotion) {
    const move = find(state, from, to, promotion);
    return { state: E.applyMove(state, move), san: E.moveToSan(state, move), move };
  }

  function run(name, fn) {
    try {
      const detail = fn();
      check(name, true, detail || '');
    } catch (error) {
      check(name, false, String(error && error.message || error));
    }
  }

  // ------------------------------------------------------- генерация ходов
  run('Perft из начальной позиции', () => {
    const state = E.initialState();
    equal('  глубина 1', perft(state, 1), 20);
    equal('  глубина 2', perft(state, 2), 400);
    equal('  глубина 3', perft(state, 3), 8902);
    equal('  глубина 4', perft(state, 4), 197281);
    return '20 / 400 / 8902 / 197281';
  });

  run('Perft «Kiwipete» (рокировки, связки, превращения)', () => {
    const state = parseFen(
      'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1');
    equal('  глубина 1', perft(state, 1), 48);
    equal('  глубина 2', perft(state, 2), 2039);
    equal('  глубина 3', perft(state, 3), 97862);
    return '48 / 2039 / 97862';
  });

  run('Perft позиции с взятием на проходе', () => {
    const state = parseFen('8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1');
    equal('  глубина 1', perft(state, 1), 14);
    equal('  глубина 2', perft(state, 2), 191);
    equal('  глубина 3', perft(state, 3), 2812);
    return '14 / 191 / 2812';
  });

  // ------------------------------------------------------- правила и статусы
  run('Детский мат и нотация SAN', () => {
    let state = E.initialState();
    const sans = [];
    for (const [from, to] of [[53, 45], [12, 28], [54, 38], [3, 39]]) {
      const result = play(state, from, to);
      sans.push(result.san);
      state = result.state;
    }
    equal('  ходы', sans, ['f3', 'e5', 'g4', 'Qh4#']);
    const status = E.getStatus(state);
    check('  мат', status.over && status.type === 'checkmate' && status.winner === 'b');
    return 'Qh4#';
  });

  run('Рокировка в короткую и длинную стороны', () => {
    let state = E.initialState();
    for (const [from, to] of [[52, 36], [12, 28], [62, 45], [1, 18], [61, 34], [5, 26]]) {
      state = play(state, from, to).state;
    }
    const kingside = find(state, 60, 62);
    const sanK = E.moveToSan(state, kingside);
    const afterK = E.applyMove(state, kingside);
    equal('  O-O', sanK, 'O-O');
    equal('  король и ладья после O-O', [afterK.board[62], afterK.board[61], afterK.board[63]],
      ['K', 'R', null]);
    equal('  права на рокировку', [afterK.castling.wK, afterK.castling.wQ], [false, false]);

    state = E.initialState();
    for (const [from, to] of [[51, 35], [12, 28], [57, 42], [1, 18],
      [58, 37], [5, 19], [59, 51], [6, 21]]) {
      state = play(state, from, to).state;
    }
    const queenside = find(state, 60, 58);
    const sanQ = E.moveToSan(state, queenside);
    const afterQ = E.applyMove(state, queenside);
    equal('  O-O-O', sanQ, 'O-O-O');
    equal('  король и ладья после O-O-O', [afterQ.board[58], afterQ.board[59], afterQ.board[56]],
      ['K', 'R', null]);
    return 'O-O / O-O-O';
  });

  run('Взятие на проходе', () => {
    let state = E.initialState();
    for (const [from, to] of [[52, 36], [8, 16], [36, 28], [11, 27]]) {
      state = play(state, from, to).state;
    }
    const epMoves = E.generateLegalMoves(state).filter((move) => move.enPassant);
    equal('  количество ходов', epMoves.length, 1);
    const ep = epMoves[0];
    const san = E.moveToSan(state, ep);
    const after = E.applyMove(state, ep);
    equal('  SAN', san, 'exd6');
    equal('  взятая пешка', ep.captured, 'p');
    equal('  доска после взятия', [after.board[19], after.board[27], after.ep], ['P', null, null]);
    return 'exd6';
  });

  run('Превращение пешки и шах после превращения', () => {
    const state = E.initialState();
    state.board = new Array(64).fill(null);
    state.board[60] = 'K';
    state.board[7] = 'k';
    state.board[8] = 'P';
    state.castling = { wK: false, wQ: false, bK: false, bQ: false };
    state.ep = null;
    state.halfmove = 0;
    state.fullmove = 1;
    state.history = [E.positionKey(state)];

    const moves = E.generateLegalMoves(state).filter((move) =>
      move.from === 8 && move.to === 0);
    equal('  четыре варианта', moves.map((move) => move.promotion).sort(),
      ['B', 'N', 'Q', 'R']);
    const queen = moves.find((move) => move.promotion === 'Q');
    const knight = moves.find((move) => move.promotion === 'N');
    equal('  SAN ферзя', E.moveToSan(state, queen), 'a8=Q+');
    equal('  SAN коня', E.moveToSan(state, knight), 'a8=N');
    const afterQ = E.applyMove(state, queen);
    const afterN = E.applyMove(state, knight);
    equal('  фигуры на доске', [afterQ.board[0], afterN.board[0]], ['Q', 'N']);
    check('  шах чёрным', E.inCheck(afterQ, 'b') && !E.inCheck(afterN, 'b'));
    return 'Q/R/B/N';
  });

  run('Пат', () => {
    const state = E.initialState();
    state.board = new Array(64).fill(null);
    state.board[0] = 'k';
    state.board[18] = 'K';
    state.board[17] = 'Q';
    state.turn = 'b';
    state.castling = { wK: false, wQ: false, bK: false, bQ: false };
    state.ep = null;
    state.halfmove = 0;
    state.fullmove = 1;
    state.history = [E.positionKey(state)];
    const status = E.getStatus(state);
    check('  статус', status.over && status.type === 'stalemate' &&
      status.winner === null && !status.check, status.type);
    return 'stalemate';
  });

  run('Ничья: недостаток материала, 50 ходов, повторение', () => {
    let state = E.initialState();
    state.board = new Array(64).fill(null);
    state.board[60] = 'K';
    state.board[4] = 'k';
    state.castling = { wK: false, wQ: false, bK: false, bQ: false };
    state.ep = null;
    state.history = [E.positionKey(state)];
    equal('  король против короля', E.getStatus(state).type, 'draw-material');
    state.board[0] = 'B';
    state.history = [E.positionKey(state)];
    equal('  король и слон против короля', E.getStatus(state).type, 'draw-material');
    state.board[0] = 'R';
    state.history = [E.positionKey(state)];
    equal('  король и ладья против короля', E.getStatus(state).type, 'playing');

    state = E.initialState();
    state.halfmove = 100;
    equal('  50 ходов', E.getStatus(state).type, 'draw-fifty');

    state = E.initialState();
    let lastType = 'playing';
    for (const [from, to] of [[62, 45], [6, 21], [45, 62], [21, 6],
      [62, 45], [6, 21], [45, 62], [21, 6]]) {
      state = play(state, from, to).state;
      lastType = E.getStatus(state).type;
    }
    equal('  троекратное повторение', lastType, 'draw-threefold');
    return 'material / fifty / threefold';
  });

  run('Связка и разрешение коллизий в SAN', () => {
    let state = E.initialState();
    state.board = new Array(64).fill(null);
    state.board[60] = 'K';
    state.board[52] = 'R';
    state.board[4] = 'r';
    state.board[0] = 'k';
    state.castling = { wK: false, wQ: false, bK: false, bQ: false };
    state.ep = null;
    state.history = [E.positionKey(state)];
    equal('  связанная ладья ходит только по линии',
      E.generateLegalMoves(state).filter((move) => move.from === 52)
        .map((move) => E.sqName(move.to)).sort(),
      ['e3', 'e4', 'e5', 'e6', 'e7', 'e8']);

    state = E.initialState();
    state.board = new Array(64).fill(null);
    state.board[60] = 'K';
    state.board[4] = 'k';
    state.board[57] = 'N';
    state.board[45] = 'N';
    state.castling = { wK: false, wQ: false, bK: false, bQ: false };
    state.ep = null;
    state.history = [E.positionKey(state)];
    const move = E.generateLegalMoves(state).find((item) =>
      item.from === 45 && item.to === 51);
    equal('  Nfd2', E.moveToSan(state, move), 'Nfd2');
    return 'pin / Nfd2';
  });

  run('Компьютер выбирает допустимый ход на всех уровнях', () => {
    const state = E.initialState();
    const details = [];
    for (const level of ['easy', 'medium', 'hard']) {
      const move = E.chooseMove(state, level);
      check('  ' + level, Boolean(move) &&
        E.generateLegalMoves(state).some((item) =>
          item.from === move.from && item.to === move.to &&
          item.promotion === move.promotion));
      if (move) details.push(level + ': ' + E.moveToSan(state, move));
    }
    return details.join(', ');
  });

  // ------------------------------------------------------- вывод
  const lines = [];
  for (const item of results.checks) {
    lines.push((item.ok ? '✓ ' : '✗ ') + item.name +
      (item.detail ? ' — ' + item.detail : ''));
  }
  lines.push('');
  if (results.failed === 0) {
    lines.push('Все проверки пройдены: ' + results.passed + '.');
  } else {
    lines.push('Пройдено: ' + results.passed + ', провалено: ' + results.failed + '.');
  }
  out.textContent = lines.join('\n');
  out.classList.add(results.failed === 0 ? 'ok' : 'fail');
  results.done = true;
})();
