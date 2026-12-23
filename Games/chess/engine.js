/* Шахматный движок: правила, нотация и компьютер-соперник.
 * Работает без интернета и зависимостей; доступен как window.ChessEngine.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.ChessEngine = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const FILES = 'abcdefgh';
  const WHITE = 'w';
  const BLACK = 'b';

  const GLYPHS = {
    K: '♚', Q: '♛', R: '♜', B: '♝', N: '♞', P: '♟',
  };

  const START_ROWS = [
    'rnbqkbnr',
    'pppppppp',
    '........',
    '........',
    '........',
    '........',
    'PPPPPPPP',
    'RNBQKBNR',
  ];

  const KNIGHT_DIRS = [
    [-2, -1], [-2, 1], [-1, -2], [-1, 2],
    [1, -2], [1, 2], [2, -1], [2, 1],
  ];
  const KING_DIRS = [
    [-1, -1], [-1, 0], [-1, 1], [0, -1],
    [0, 1], [1, -1], [1, 0], [1, 1],
  ];
  const ROOK_DIRS = [[-1, 0], [1, 0], [0, -1], [0, 1]];
  const BISHOP_DIRS = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
  const QUEEN_DIRS = ROOK_DIRS.concat(BISHOP_DIRS);

  // ------------------------------------------------------------- утилиты
  const rankOf = (sq) => sq >> 3;          // 0 = 8-я горизонталь
  const fileOf = (sq) => sq & 7;           // 0 = файл a
  const inBoard = (r, c) => r >= 0 && r < 8 && c >= 0 && c < 8;
  const sqIndex = (r, c) => r * 8 + c;
  const sqName = (sq) => FILES[fileOf(sq)] + (8 - rankOf(sq));
  const opposite = (color) => (color === WHITE ? BLACK : WHITE);
  const colorOf = (piece) => (piece === piece.toUpperCase() ? WHITE : BLACK);
  const sameColor = (a, b) => (a === a.toUpperCase()) === (b === b.toUpperCase());

  function initialState() {
    const board = new Array(64);
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const ch = START_ROWS[r][c];
        board[sqIndex(r, c)] = ch === '.' ? null : ch;
      }
    }
    const state = {
      board,
      turn: WHITE,
      castling: { wK: true, wQ: true, bK: true, bQ: true },
      ep: null,
      halfmove: 0,
      fullmove: 1,
      history: [],
    };
    state.history = [positionKey(state)];
    return state;
  }

  function cloneState(state) {
    return {
      board: state.board.slice(),
      turn: state.turn,
      castling: {
        wK: state.castling.wK,
        wQ: state.castling.wQ,
        bK: state.castling.bK,
        bQ: state.castling.bQ,
      },
      ep: state.ep,
      halfmove: state.halfmove,
      fullmove: state.fullmove,
      history: state.history ? state.history.slice() : [],
    };
  }

  function castlingString(c) {
    return (c.wK ? 'K' : '') + (c.wQ ? 'Q' : '') +
           (c.bK ? 'k' : '') + (c.bQ ? 'q' : '') || '-';
  }

  function positionKey(state) {
    let board = '';
    for (let i = 0; i < 64; i++) board += state.board[i] || '.';
    return board + ' ' + state.turn + ' ' + castlingString(state.castling) +
           ' ' + (state.ep == null ? '-' : state.ep);
  }

  function findKing(board, color) {
    const king = color === WHITE ? 'K' : 'k';
    for (let i = 0; i < 64; i++) if (board[i] === king) return i;
    return -1;
  }

  // --------------------------------------------------- атака и шах
  function isSquareAttacked(board, sq, byColor) {
    const r = rankOf(sq);
    const c = fileOf(sq);

    // Пешки: белые бьют вверх (в сторону меньших r), чёрные — вниз.
    const pawnRow = byColor === WHITE ? r + 1 : r - 1;
    if (inBoard(pawnRow, c - 1)) {
      const p = board[sqIndex(pawnRow, c - 1)];
      if (p === (byColor === WHITE ? 'P' : 'p')) return true;
    }
    if (inBoard(pawnRow, c + 1)) {
      const p = board[sqIndex(pawnRow, c + 1)];
      if (p === (byColor === WHITE ? 'P' : 'p')) return true;
    }

    // Кони
    const knight = byColor === WHITE ? 'N' : 'n';
    for (const [dr, dc] of KNIGHT_DIRS) {
      const nr = r + dr, nc = c + dc;
      if (inBoard(nr, nc) && board[sqIndex(nr, nc)] === knight) return true;
    }

    // Король
    const king = byColor === WHITE ? 'K' : 'k';
    for (const [dr, dc] of KING_DIRS) {
      const nr = r + dr, nc = c + dc;
      if (inBoard(nr, nc) && board[sqIndex(nr, nc)] === king) return true;
    }

    // Ладьи и ферзи
    const rook = byColor === WHITE ? 'R' : 'r';
    const queen = byColor === WHITE ? 'Q' : 'q';
    for (const [dr, dc] of ROOK_DIRS) {
      let nr = r + dr, nc = c + dc;
      while (inBoard(nr, nc)) {
        const p = board[sqIndex(nr, nc)];
        if (p) {
          if (p === rook || p === queen) return true;
          break;
        }
        nr += dr; nc += dc;
      }
    }

    // Слоны и ферзи
    const bishop = byColor === WHITE ? 'B' : 'b';
    for (const [dr, dc] of BISHOP_DIRS) {
      let nr = r + dr, nc = c + dc;
      while (inBoard(nr, nc)) {
        const p = board[sqIndex(nr, nc)];
        if (p) {
          if (p === bishop || p === queen) return true;
          break;
        }
        nr += dr; nc += dc;
      }
    }
    return false;
  }

  function inCheck(state, color) {
    const king = findKing(state.board, color);
    if (king < 0) return false;
    return isSquareAttacked(state.board, king, opposite(color));
  }

  // --------------------------------------------------- генерация ходов
  function baseMove(from, to, piece, captured, extra) {
    return Object.assign({
      from,
      to,
      piece,
      color: colorOf(piece),
      captured: captured || null,
      promotion: null,
      castle: null,
      enPassant: false,
      double: false,
    }, extra || {});
  }

  function addPawnMove(moves, from, to, piece, captured, extra) {
    const promoRank = colorOf(piece) === WHITE ? 0 : 7;
    if (rankOf(to) === promoRank) {
      for (const promotion of ['Q', 'R', 'B', 'N']) {
        moves.push(baseMove(from, to, piece, captured,
          Object.assign({}, extra, { promotion })));
      }
    } else {
      moves.push(baseMove(from, to, piece, captured, extra));
    }
  }

  function addSliding(board, moves, from, dirs, piece) {
    const color = colorOf(piece);
    const r = rankOf(from), c = fileOf(from);
    for (const [dr, dc] of dirs) {
      let nr = r + dr, nc = c + dc;
      while (inBoard(nr, nc)) {
        const to = sqIndex(nr, nc);
        const target = board[to];
        if (target) {
          if (colorOf(target) !== color) moves.push(baseMove(from, to, piece, target));
          break;
        }
        moves.push(baseMove(from, to, piece, null));
        nr += dr; nc += dc;
      }
    }
  }

  function generatePseudoMoves(state, color) {
    color = color || state.turn;
    const board = state.board;
    const moves = [];

    for (let from = 0; from < 64; from++) {
      const piece = board[from];
      if (!piece || colorOf(piece) !== color) continue;
      const upper = piece.toUpperCase();
      const r = rankOf(from), c = fileOf(from);

      if (upper === 'P') {
        const dir = color === WHITE ? -1 : 1;
        const startRank = color === WHITE ? 6 : 1;
        const oneR = r + dir;
        if (inBoard(oneR, c) && !board[sqIndex(oneR, c)]) {
          addPawnMove(moves, from, sqIndex(oneR, c), piece, null);
          const twoR = r + dir * 2;
          if (r === startRank && !board[sqIndex(twoR, c)]) {
            moves.push(baseMove(from, sqIndex(twoR, c), piece, null, { double: true }));
          }
        }
        for (const dc of [-1, 1]) {
          const nc = c + dc;
          if (!inBoard(oneR, nc)) continue;
          const to = sqIndex(oneR, nc);
          const target = board[to];
          if (target && colorOf(target) !== color) {
            addPawnMove(moves, from, to, piece, target);
          } else if (!target && state.ep === to) {
            const capSq = to + (color === WHITE ? 8 : -8);
            const capPiece = board[capSq];
            addPawnMove(moves, from, to, piece, capPiece, { enPassant: true });
          }
        }
      } else if (upper === 'N') {
        for (const [dr, dc] of KNIGHT_DIRS) {
          const nr = r + dr, nc = c + dc;
          if (!inBoard(nr, nc)) continue;
          const to = sqIndex(nr, nc);
          const target = board[to];
          if (!target || colorOf(target) !== color) {
            moves.push(baseMove(from, to, piece, target || null));
          }
        }
      } else if (upper === 'B') {
        addSliding(board, moves, from, BISHOP_DIRS, piece);
      } else if (upper === 'R') {
        addSliding(board, moves, from, ROOK_DIRS, piece);
      } else if (upper === 'Q') {
        addSliding(board, moves, from, QUEEN_DIRS, piece);
      } else if (upper === 'K') {
        for (const [dr, dc] of KING_DIRS) {
          const nr = r + dr, nc = c + dc;
          if (!inBoard(nr, nc)) continue;
          const to = sqIndex(nr, nc);
          const target = board[to];
          if (!target || colorOf(target) !== color) {
            moves.push(baseMove(from, to, piece, target || null));
          }
        }
        // Рокировки
        const enemy = opposite(color);
        if (color === WHITE && from === 60 && board[60] === 'K') {
          if (state.castling.wK && board[63] === 'R' && board[61] === null &&
              board[62] === null &&
              !isSquareAttacked(board, 60, enemy) &&
              !isSquareAttacked(board, 61, enemy) &&
              !isSquareAttacked(board, 62, enemy)) {
            moves.push(baseMove(from, 62, piece, null, { castle: 'K' }));
          }
          if (state.castling.wQ && board[56] === 'R' && board[59] === null &&
              board[58] === null && board[57] === null &&
              !isSquareAttacked(board, 60, enemy) &&
              !isSquareAttacked(board, 59, enemy) &&
              !isSquareAttacked(board, 58, enemy)) {
            moves.push(baseMove(from, 58, piece, null, { castle: 'Q' }));
          }
        } else if (color === BLACK && from === 4 && board[4] === 'k') {
          if (state.castling.bK && board[7] === 'r' && board[5] === null &&
              board[6] === null &&
              !isSquareAttacked(board, 4, enemy) &&
              !isSquareAttacked(board, 5, enemy) &&
              !isSquareAttacked(board, 6, enemy)) {
            moves.push(baseMove(from, 6, piece, null, { castle: 'K' }));
          }
          if (state.castling.bQ && board[0] === 'r' && board[3] === null &&
              board[2] === null && board[1] === null &&
              !isSquareAttacked(board, 4, enemy) &&
              !isSquareAttacked(board, 3, enemy) &&
              !isSquareAttacked(board, 2, enemy)) {
            moves.push(baseMove(from, 2, piece, null, { castle: 'Q' }));
          }
        }
      }
    }
    return moves;
  }

  function makeMove(state, move, keepHistory) {
    const next = cloneState(state);
    const board = next.board;
    const piece = board[move.from];
    const color = colorOf(piece);
    const upper = piece.toUpperCase();

    board[move.from] = null;

    if (move.enPassant) {
      const capSq = move.to + (color === WHITE ? 8 : -8);
      board[capSq] = null;
    }

    let placed = piece;
    if (move.promotion) {
      placed = color === WHITE ? move.promotion.toUpperCase() : move.promotion.toLowerCase();
    }
    board[move.to] = placed;

    if (move.castle) {
      if (move.castle === 'K') {
        board[move.from + 1] = board[move.from + 3];
        board[move.from + 3] = null;
      } else {
        board[move.from - 1] = board[move.from - 4];
        board[move.from - 4] = null;
      }
    }

    // Права на рокировку
    if (upper === 'K') {
      if (color === WHITE) { next.castling.wK = false; next.castling.wQ = false; }
      else { next.castling.bK = false; next.castling.bQ = false; }
    }
    const fromRook = { 63: 'wK', 56: 'wQ', 7: 'bK', 0: 'bQ' };
    const capturedRook = { 63: 'wK', 56: 'wQ', 7: 'bK', 0: 'bQ' };
    if (fromRook[move.from]) next.castling[fromRook[move.from]] = false;
    if (capturedRook[move.to]) next.castling[capturedRook[move.to]] = false;

    // Взятие на проходе
    if (upper === 'P' && Math.abs(move.to - move.from) === 16) {
      next.ep = (move.from + move.to) / 2;
    } else {
      next.ep = null;
    }

    const isCapture = Boolean(state.board[move.to] || move.enPassant);
    if (upper === 'P' || isCapture) next.halfmove = 0;
    else next.halfmove = state.halfmove + 1;

    if (color === BLACK) next.fullmove = state.fullmove + 1;
    next.turn = opposite(color);

    if (keepHistory) {
      next.history = state.history ? state.history.slice() : [];
      next.history.push(positionKey(next));
    } else {
      next.history = [];
    }
    return next;
  }

  function applyMove(state, move) {
    return makeMove(state, move, true);
  }

  function generateLegalMoves(state, color) {
    color = color || state.turn;
    const pseudo = generatePseudoMoves(state, color);
    const legal = [];
    for (const move of pseudo) {
      const next = makeMove(state, move, false);
      const king = findKing(next.board, color);
      if (king < 0 || !isSquareAttacked(next.board, king, opposite(move.color))) {
        legal.push(move);
      }
    }
    return legal;
  }

  // --------------------------------------------------- статус партии
  function insufficientMaterial(board) {
    let minors = 0;
    let bishops = 0;
    let bishopSquareColor = null;
    let sameBishopColor = true;
    for (let i = 0; i < 64; i++) {
      const p = board[i];
      if (!p) continue;
      const upper = p.toUpperCase();
      if (upper === 'K') continue;
      if (upper === 'P' || upper === 'R' || upper === 'Q') return false;
      minors++;
      if (upper === 'B') {
        bishops++;
        const color = (rankOf(i) + fileOf(i)) & 1;
        if (bishopSquareColor === null) bishopSquareColor = color;
        else if (bishopSquareColor !== color) sameBishopColor = false;
      }
    }
    if (minors <= 1) return true;
    if (minors === bishops && sameBishopColor) return true;
    return false;
  }

  function repetitionCount(state) {
    if (!state.history || !state.history.length) return 1;
    const key = positionKey(state);
    let count = 0;
    for (const item of state.history) if (item === key) count++;
    return count;
  }

  function getStatus(state, precomputedMoves) {
    const legalMoves = precomputedMoves || generateLegalMoves(state);
    const check = inCheck(state, state.turn);
    if (!legalMoves.length) {
      if (check) {
        return {
          over: true, type: 'checkmate', winner: opposite(state.turn),
          check: true, legalMoves: [],
        };
      }
      return {
        over: true, type: 'stalemate', winner: null,
        check: false, legalMoves: [],
      };
    }
    if (state.halfmove >= 100) {
      return { over: true, type: 'draw-fifty', winner: null, check, legalMoves };
    }
    if (repetitionCount(state) >= 3) {
      return { over: true, type: 'draw-threefold', winner: null, check, legalMoves };
    }
    if (insufficientMaterial(state.board)) {
      return { over: true, type: 'draw-material', winner: null, check, legalMoves };
    }
    return {
      over: false, type: check ? 'check' : 'playing', winner: null,
      check, legalMoves,
    };
  }

  // --------------------------------------------------- нотация SAN
  function moveToSan(state, move) {
    const piece = state.board[move.from] || move.piece;
    const upper = piece.toUpperCase();
    let san;

    if (move.castle) {
      san = move.castle === 'K' ? 'O-O' : 'O-O-O';
    } else {
      const target = state.board[move.to];
      const isCapture = Boolean(target || move.enPassant);
      if (upper === 'P') {
        san = (isCapture ? FILES[fileOf(move.from)] + 'x' : '') + sqName(move.to);
        if (move.promotion) san += '=' + move.promotion;
      } else {
        let disambiguation = '';
        if (upper !== 'K') {
          const rivals = generateLegalMoves(state).filter((m) =>
            m.from !== move.from && m.to === move.to &&
            (state.board[m.from] || '').toUpperCase() === upper);
          if (rivals.length) {
            const sameFile = rivals.some((m) => fileOf(m.from) === fileOf(move.from));
            const sameRank = rivals.some((m) => rankOf(m.from) === rankOf(move.from));
            if (!sameFile) disambiguation = FILES[fileOf(move.from)];
            else if (!sameRank) disambiguation = String(8 - rankOf(move.from));
            else disambiguation = sqName(move.from);
          }
        }
        san = upper + disambiguation + (isCapture ? 'x' : '') + sqName(move.to);
      }
    }

    const next = makeMove(state, move, false);
    if (inCheck(next, next.turn)) {
      san += generateLegalMoves(next).length ? '+' : '#';
    }
    return san;
  }

  // --------------------------------------------------- оценка позиции
  const VALUE = { P: 100, N: 320, B: 330, R: 500, Q: 900, K: 20000 };
  const TABLES = {
    P: [
      0, 0, 0, 0, 0, 0, 0, 0,
      50, 50, 50, 50, 50, 50, 50, 50,
      10, 10, 20, 30, 30, 20, 10, 10,
      5, 5, 10, 25, 25, 10, 5, 5,
      0, 0, 0, 20, 20, 0, 0, 0,
      5, -5, -10, 0, 0, -10, -5, 5,
      5, 10, 10, -20, -20, 10, 10, 5,
      0, 0, 0, 0, 0, 0, 0, 0,
    ],
    N: [
      -50, -40, -30, -30, -30, -30, -40, -50,
      -40, -20, 0, 5, 5, 0, -20, -40,
      -30, 5, 10, 15, 15, 10, 5, -30,
      -30, 0, 15, 20, 20, 15, 0, -30,
      -30, 5, 15, 20, 20, 15, 5, -30,
      -30, 0, 10, 15, 15, 10, 0, -30,
      -40, -20, 0, 0, 0, 0, -20, -40,
      -50, -40, -30, -30, -30, -30, -40, -50,
    ],
    B: [
      -20, -10, -10, -10, -10, -10, -10, -20,
      -10, 0, 0, 0, 0, 0, 0, -10,
      -10, 0, 5, 10, 10, 5, 0, -10,
      -10, 5, 5, 10, 10, 5, 5, -10,
      -10, 0, 10, 10, 10, 10, 0, -10,
      -10, 10, 10, 10, 10, 10, 10, -10,
      -10, 5, 0, 0, 0, 0, 5, -10,
      -20, -10, -10, -10, -10, -10, -10, -20,
    ],
    R: [
      0, 0, 0, 0, 0, 0, 0, 0,
      5, 10, 10, 10, 10, 10, 10, 5,
      -5, 0, 0, 0, 0, 0, 0, -5,
      -5, 0, 0, 0, 0, 0, 0, -5,
      -5, 0, 0, 0, 0, 0, 0, -5,
      -5, 0, 0, 0, 0, 0, 0, -5,
      -5, 0, 0, 0, 0, 0, 0, -5,
      0, 0, 0, 5, 5, 0, 0, 0,
    ],
    Q: [
      -20, -10, -10, -5, -5, -10, -10, -20,
      -10, 0, 0, 0, 0, 0, 0, -10,
      -10, 0, 5, 5, 5, 5, 0, -10,
      -5, 0, 5, 5, 5, 5, 0, -5,
      0, 0, 5, 5, 5, 5, 0, -5,
      -10, 5, 5, 5, 5, 5, 0, -10,
      -10, 0, 5, 0, 0, 0, 0, -10,
      -20, -10, -10, -5, -5, -10, -10, -20,
    ],
    K: [
      -30, -40, -40, -50, -50, -40, -40, -30,
      -30, -40, -40, -50, -50, -40, -40, -30,
      -30, -40, -40, -50, -50, -40, -40, -30,
      -30, -40, -40, -50, -50, -40, -40, -30,
      -20, -30, -30, -40, -40, -30, -30, -20,
      -10, -20, -20, -20, -20, -20, -20, -10,
      20, 20, 0, 0, 0, 0, 20, 20,
      20, 30, 10, 0, 0, 10, 30, 20,
    ],
  };

  function evaluateWhite(state) {
    let score = 0;
    let whiteBishops = 0;
    let blackBishops = 0;
    const board = state.board;
    for (let i = 0; i < 64; i++) {
      const piece = board[i];
      if (!piece) continue;
      const upper = piece.toUpperCase();
      if (piece === upper) {
        score += VALUE[upper] + TABLES[upper][i];
        if (upper === 'B') whiteBishops++;
      } else {
        score -= VALUE[upper] + TABLES[upper][i ^ 56];
        if (upper === 'B') blackBishops++;
      }
    }
    if (whiteBishops >= 2) score += 25;
    if (blackBishops >= 2) score -= 25;
    return score;
  }

  function materialBalance(state) {
    let diff = 0;
    for (let i = 0; i < 64; i++) {
      const piece = state.board[i];
      if (!piece) continue;
      const value = VALUE[piece.toUpperCase()];
      if (value === VALUE.K) continue;
      diff += piece === piece.toUpperCase() ? value : -value;
    }
    return diff;
  }

  // --------------------------------------------------- компьютер
  const MATE = 100000;
  const LEVELS = {
    easy: { depth: 1, noise: 90, randomChance: 0.22 },
    medium: { depth: 2, noise: 20, randomChance: 0 },
    hard: { depth: 3, noise: 0, randomChance: 0 },
  };

  function orderScore(move) {
    let score = 0;
    if (move.captured) {
      score += 10 * VALUE[move.captured.toUpperCase()] - VALUE[move.piece.toUpperCase()];
    }
    if (move.promotion) score += VALUE[move.promotion] + 800;
    if (move.castle) score += 70;
    return score;
  }

  function orderedMoves(state, moves) {
    return moves.slice().sort((a, b) => orderScore(b) - orderScore(a));
  }

  function evaluateForTurn(state) {
    const whiteScore = evaluateWhite(state);
    return state.turn === WHITE ? whiteScore : -whiteScore;
  }

  function search(state, depth, alpha, beta, ply) {
    const moves = generateLegalMoves(state);
    if (!moves.length) {
      return inCheck(state, state.turn) ? -MATE + ply : 0;
    }
    if (depth <= 0) return evaluateForTurn(state);

    const ordered = orderedMoves(state, moves);
    let best = -Infinity;
    for (const move of ordered) {
      const next = makeMove(state, move, false);
      const score = -search(next, depth - 1, -beta, -alpha, ply + 1);
      if (score > best) best = score;
      if (score > alpha) alpha = score;
      if (alpha >= beta) break;
    }
    return best;
  }

  function chooseMove(state, level) {
    const legal = generateLegalMoves(state);
    if (!legal.length) return null;
    const cfg = LEVELS[level] || LEVELS.medium;

    if (cfg.randomChance && Math.random() < cfg.randomChance) {
      return legal[Math.floor(Math.random() * legal.length)];
    }

    const ordered = orderedMoves(state, legal);
    const useRootPruning = cfg.noise === 0;
    const scored = [];
    let alpha = -Infinity;

    for (const move of ordered) {
      const next = makeMove(state, move, false);
      const score = -search(
        next,
        cfg.depth - 1,
        -Infinity,
        useRootPruning ? -alpha : Infinity,
        1
      );
      scored.push({ move, score });
      if (score > alpha) alpha = score;
    }

    let bestScore = -Infinity;
    for (const item of scored) if (item.score > bestScore) bestScore = item.score;

    if (!cfg.noise) {
      const best = scored.filter((item) => item.score === bestScore);
      return best[Math.floor(Math.random() * best.length)].move;
    }

    const pool = scored.filter((item) => item.score >= bestScore - cfg.noise);
    return pool[Math.floor(Math.random() * pool.length)].move;
  }

  // Дополнительные помощники для интерфейса и тестов
  function findMove(state, from, to, promotion) {
    const legal = generateLegalMoves(state);
    return legal.filter((m) =>
      m.from === from && m.to === to &&
      (!promotion || m.promotion === promotion));
  }

  return {
    WHITE,
    BLACK,
    FILES,
    GLYPHS,
    VALUE,
    LEVELS,
    initialState,
    cloneState,
    positionKey,
    rankOf,
    fileOf,
    sqIndex,
    sqName,
    opposite,
    colorOf,
    inCheck,
    isSquareAttacked,
    generateLegalMoves,
    findMove,
    applyMove,
    getStatus,
    insufficientMaterial,
    moveToSan,
    evaluateWhite,
    materialBalance,
    chooseMove,
    findKing,
  };
});
