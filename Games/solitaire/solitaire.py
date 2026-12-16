#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Косынка (Klondike) — пасьянс на Python + tkinter.

Запуск:  python3 solitaire.py
Управление: мышь (перетаскивание), двойной клик / правая кнопка — в дом,
N — новая игра, U — отмена хода.
"""

import copy
import random
import time
import tkinter as tk
from tkinter import messagebox

SUITS = ("♠", "♥", "♦", "♣")
RED_SUITS = {"♥", "♦"}
RANK_LABELS = {1: "A", 11: "J", 12: "Q", 13: "K"}

TABLE_BG = "#155d27"
BAR_BG = "#0c3a16"
CARD_BG = "#fbfbf7"
CARD_BORDER = "#8f8f8f"
CARD_RED = "#c62828"
CARD_BLACK = "#202124"
BACK_BG = "#1f4e9c"
BACK_INNER = "#2f6bd8"
SLOT_OUTLINE = "#2f7a43"
SLOT_TEXT = "#3d8f52"
HIGHLIGHT = "#ffd54f"

FONT_FAMILY = "DejaVu Sans"


class Card:
    """Одна игральная карта."""

    __slots__ = ("suit", "rank", "face_up")

    def __init__(self, suit, rank, face_up=False):
        self.suit = suit
        self.rank = rank
        self.face_up = face_up

    @property
    def color(self):
        return "red" if self.suit in RED_SUITS else "black"

    @property
    def label(self):
        return RANK_LABELS.get(self.rank, str(self.rank))

    def __repr__(self):
        return f"{self.label}{self.suit}"


class SolitaireApp:
    def __init__(self, root):
        self.root = root
        root.title("Косынка")
        root.geometry("1100x780")
        root.minsize(820, 600)
        root.configure(bg=BAR_BG)

        self.draw_count = 1
        self.moves = 0
        self.undo_stack = []
        self.drag = None
        self.mouse = None
        self.hit_boxes = []
        self.positions = {}
        self.col_bottoms = [0] * 7
        self.finished = False
        self.start_time = time.time()

        self._build_ui()
        self.new_game()
        self._tick()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        bar = tk.Frame(self.root, bg=BAR_BG, padx=10, pady=8)
        bar.pack(side="top", fill="x")

        def make_button(text, command):
            button = tk.Button(
                bar,
                text=text,
                command=command,
                bg="#2e7d32",
                fg="white",
                activebackground="#388e3c",
                activeforeground="white",
                relief="flat",
                bd=0,
                padx=14,
                pady=5,
                font=(FONT_FAMILY, 11),
                cursor="hand2",
            )
            button.pack(side="left", padx=(0, 8))
            return button

        make_button("Новая игра (N)", self.new_game)
        make_button("Отмена (U)", self.undo)
        self.deal_button = make_button("Раздача: по 1", self.toggle_draw)

        self.info = tk.Label(
            bar,
            text="Ходы: 0    Время: 00:00",
            bg=BAR_BG,
            fg="#dff0d8",
            font=(FONT_FAMILY, 11),
        )
        self.info.pack(side="right")

        self.canvas = tk.Canvas(self.root, bg=TABLE_BG, highlightthickness=0, bd=0)
        self.canvas.pack(side="top", fill="both", expand=True)

        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<Double-Button-1>", self.on_double_click)
        self.canvas.bind("<B1-Motion>", self.on_motion)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-3>", self.on_right_click)

        self.root.bind("<KeyPress>", self._on_key)

    def _on_key(self, event):
        if event.keysym in ("n", "N", "Cyrillic_te", "Cyrillic_Te"):
            self.new_game()
        elif event.keysym in ("u", "U", "Cyrillic_ghe", "Cyrillic_Ghe"):
            self.undo()

    # --------------------------------------------------------------- state
    def new_game(self):
        deck = [Card(suit, rank) for suit in SUITS for rank in range(1, 14)]
        random.shuffle(deck)

        self.tableau = [[] for _ in range(7)]
        for column in range(7):
            for row in range(column + 1):
                card = deck.pop()
                card.face_up = row == column
                self.tableau[column].append(card)

        self.stock = deck
        self.waste = []
        self.foundations = {suit: [] for suit in SUITS}
        self.moves = 0
        self.undo_stack = []
        self.drag = None
        self.mouse = None
        self.finished = False
        self.start_time = time.time()
        self.update_info()
        self.redraw()

    def _snapshot(self):
        return {
            "stock": copy.deepcopy(self.stock),
            "waste": copy.deepcopy(self.waste),
            "tableau": copy.deepcopy(self.tableau),
            "foundations": copy.deepcopy(self.foundations),
            "moves": self.moves,
        }

    def _push_undo(self):
        self.undo_stack.append(self._snapshot())
        if len(self.undo_stack) > 300:
            self.undo_stack.pop(0)

    def undo(self):
        if not self.undo_stack:
            return
        state = self.undo_stack.pop()
        self.stock = state["stock"]
        self.waste = state["waste"]
        self.tableau = state["tableau"]
        self.foundations = state["foundations"]
        self.moves = state["moves"]
        self.finished = False
        self.drag = None
        self.update_info()
        self.redraw()

    def toggle_draw(self):
        self.draw_count = 3 if self.draw_count == 1 else 1
        self.deal_button.config(text=f"Раздача: по {self.draw_count}")
        self.redraw()

    def update_info(self):
        elapsed = int(time.time() - self.start_time)
        self.info.config(
            text=f"Ходы: {self.moves}    Время: {elapsed // 60:02d}:{elapsed % 60:02d}"
        )

    def _tick(self):
        self.update_info()
        self.root.after(1000, self._tick)

    # -------------------------------------------------------------- layout
    def compute_layout(self):
        width = max(self.canvas.winfo_width(), 200)
        height = max(self.canvas.winfo_height(), 200)
        margin = max(10, int(width * 0.015))
        avail_w = width - 2 * margin

        base_w = min(avail_w, 1000)
        card_w = base_w / 7.55
        gap = (base_w - 7 * card_w) / 6
        card_h = card_w * 1.42
        gap_v = max(14, card_h * 0.18)

        max_card_h = (height - 2 * margin - gap_v) / 3.15
        if card_h > max_card_h:
            card_h = max_card_h
            card_w = card_h / 1.42
            gap = min(gap, card_w * 0.18)

        total_w = 7 * card_w + 6 * gap
        left = (width - total_w) / 2

        self.card_w = card_w
        self.card_h = card_h
        self.top_y = margin
        self.table_y = margin + card_h + gap_v
        self.col_x = [left + i * (card_w + gap) for i in range(7)]
        self.positions = {
            "stock": (self.col_x[0], self.top_y),
            "waste": (self.col_x[1], self.top_y),
            "foundations": [(self.col_x[3 + i], self.top_y) for i in range(4)],
            "tableau": [(self.col_x[i], self.table_y) for i in range(7)],
        }

    def pile_offsets(self, pile):
        count = len(pile)
        if count <= 1:
            return [0.0] * count

        height = self.canvas.winfo_height()
        avail = max(self.card_h * 0.9, height - self.table_y - self.card_h - 12)
        closed = sum(1 for card in pile[:-1] if not card.face_up)
        opened = (count - 1) - closed
        step_closed = self.card_h * 0.13
        step_open = self.card_h * 0.24
        total = closed * step_closed + opened * step_open
        if total > avail:
            scale = avail / total
            step_closed *= scale
            step_open *= scale

        offsets = [0.0]
        for index in range(1, count):
            step = step_closed if not pile[index - 1].face_up else step_open
            offsets.append(offsets[-1] + step)
        return offsets

    # ------------------------------------------------------------- drawing
    def round_rect(self, x1, y1, x2, y2, radius, **kwargs):
        radius = max(2, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [
            x1 + radius, y1,
            x2 - radius, y1,
            x2, y1,
            x2, y1 + radius,
            x2, y2 - radius,
            x2, y2,
            x2 - radius, y2,
            x1 + radius, y2,
            x1, y2,
            x1, y2 - radius,
            x1, y1 + radius,
            x1, y1,
        ]
        return self.canvas.create_polygon(
            points, smooth=True, splinesteps=8, **kwargs
        )

    def draw_card(self, x, y, card):
        cw, ch = self.card_w, self.card_h
        radius = cw * 0.08
        self.round_rect(x, y, x + cw, y + ch, radius, fill=CARD_BG,
                        outline=CARD_BORDER, width=1)

        if not card.face_up:
            self.round_rect(
                x + cw * 0.07, y + ch * 0.05, x + cw * 0.93, y + ch * 0.95,
                radius * 0.7, fill=BACK_BG, outline="#12315f", width=1,
            )
            for k in range(1, 5):
                yy = y + ch * 0.05 + (ch * 0.9) * k / 5
                self.canvas.create_line(
                    x + cw * 0.1, yy, x + cw * 0.9, yy,
                    fill=BACK_INNER, width=1,
                )
            return

        color = CARD_RED if card.color == "red" else CARD_BLACK
        rank_size = max(8, int(ch * 0.17))
        suit_size = max(10, int(ch * 0.38))

        self.canvas.create_text(
            x + cw * 0.09, y + ch * 0.06, text=card.label, anchor="nw",
            fill=color, font=(FONT_FAMILY, rank_size, "bold"),
        )
        self.canvas.create_text(
            x + cw * 0.91, y + ch * 0.94, text=card.label, anchor="se",
            fill=color, font=(FONT_FAMILY, rank_size, "bold"),
        )
        self.canvas.create_text(
            x + cw * 0.5, y + ch * 0.52, text=card.suit,
            fill=color, font=(FONT_FAMILY, suit_size, "bold"),
        )

    def draw_slot(self, x, y, label="", outline=SLOT_OUTLINE):
        cw, ch = self.card_w, self.card_h
        self.round_rect(
            x, y, x + cw, y + ch, cw * 0.08,
            fill="", outline=outline, width=2,
        )
        if label:
            self.canvas.create_text(
                x + cw / 2, y + ch / 2, text=label, fill=SLOT_TEXT,
                font=(FONT_FAMILY, max(12, int(ch * 0.38)), "bold"),
            )

    def redraw(self):
        self.compute_layout()
        self.canvas.delete("all")
        self.hit_boxes = []
        drag = self.drag
        skip = drag["src"] if drag else None
        target = None
        if drag and self.mouse:
            target = self.find_drop(self.mouse[0], self.mouse[1])

        # --- колода
        sx, sy = self.positions["stock"]
        self.draw_slot(sx, sy)
        if self.stock:
            layers = min(3, len(self.stock))
            for k in range(layers - 1, -1, -1):
                self.draw_back_layer(sx + k * 2, sy + k * 2)
            self.draw_card(sx, sy, self.stock[-1])
        else:
            self.canvas.create_text(
                sx + self.card_w / 2, sy + self.card_h / 2, text="↻",
                fill=SLOT_TEXT, font=(FONT_FAMILY, max(16, int(self.card_h * 0.42))),
            )
        self.hit_boxes.append(((sx, sy, sx + self.card_w, sy + self.card_h), ("stock",)))

        # --- сброс
        wx, wy = self.positions["waste"]
        self.draw_slot(wx, wy)
        count = len(self.waste)
        shown = min(3, count) if self.draw_count == 3 else min(1, count)
        start = count - shown
        for j in range(shown):
            index = start + j
            if skip and skip[0] == "waste" and skip[1] == index:
                continue
            offset = j * self.card_w * 0.26 if shown > 1 else 0
            self.draw_card(wx + offset, wy, self.waste[index])
            self.hit_boxes.append((
                (wx + offset, wy, wx + offset + self.card_w, wy + self.card_h),
                ("waste", index),
            ))

        # --- дома
        for i, suit in enumerate(SUITS):
            fx, fy = self.positions["foundations"][i]
            pile = self.foundations[suit]
            self.draw_slot(fx, fy, suit if not pile else "")
            if pile:
                index = len(pile) - 1
                if skip and skip[0] == "foundation" and skip[1] == suit:
                    index -= 1
                if index >= 0:
                    self.draw_card(fx, fy, pile[index])
                    self.hit_boxes.append((
                        (fx, fy, fx + self.card_w, fy + self.card_h),
                        ("foundation", suit),
                    ))

        # --- столбцы
        for i in range(7):
            tx, ty = self.positions["tableau"][i]
            pile = self.tableau[i]
            if not pile:
                self.draw_slot(tx, ty)
                self.col_bottoms[i] = ty + self.card_h
                continue
            offsets = self.pile_offsets(pile)
            bottom = ty + self.card_h
            for j, card in enumerate(pile):
                if skip and skip[0] == "tableau" and skip[1] == i and j >= skip[2]:
                    continue
                yy = ty + offsets[j]
                self.draw_card(tx, yy, card)
                bottom = max(bottom, yy + self.card_h)
                self.hit_boxes.append((
                    (tx, yy, tx + self.card_w, yy + self.card_h),
                    ("tableau", i, j),
                ))
            self.col_bottoms[i] = bottom

        # --- подсветка цели
        if target:
            self._draw_target_highlight(target)

        # --- перетаскиваемая стопка
        if drag:
            for i, card in enumerate(drag["cards"]):
                self.draw_card(drag["x"], drag["y"] + i * self.card_h * 0.22, card)

    def draw_back_layer(self, x, y):
        cw, ch = self.card_w, self.card_h
        self.round_rect(x, y, x + cw, y + ch, cw * 0.08,
                        fill=BACK_BG, outline="#12315f", width=1)

    def _draw_target_highlight(self, target):
        if target[0] == "foundation":
            i = SUITS.index(target[1])
            x, y = self.positions["foundations"][i]
            self.round_rect(x - 2, y - 2, x + self.card_w + 2, y + self.card_h + 2,
                            self.card_w * 0.08, fill="", outline=HIGHLIGHT, width=3)
        else:
            i = target[1]
            x, y = self.positions["tableau"][i]
            pile = self.tableau[i]
            if pile:
                y += self.pile_offsets(pile)[-1]
            self.round_rect(x - 2, y - 2, x + self.card_w + 2, y + self.card_h + 2,
                            self.card_w * 0.08, fill="", outline=HIGHLIGHT, width=3)

    # ----------------------------------------------------------- hit tests
    def hit_test(self, x, y):
        for rect, info in reversed(self.hit_boxes):
            x1, y1, x2, y2 = rect
            if x1 <= x <= x2 and y1 <= y <= y2:
                return rect, info
        return None

    def find_drop(self, x, y):
        drag = self.drag
        if not drag:
            return None
        cards = drag["cards"]
        src = drag["src"]

        for i, suit in enumerate(SUITS):
            fx, fy = self.positions["foundations"][i]
            if (fx - 4 <= x <= fx + self.card_w + 4
                    and fy - 4 <= y <= fy + self.card_h + 4):
                if (len(cards) == 1 and self._can_foundation(cards[0], suit)
                        and not (src[0] == "foundation" and src[1] == suit)):
                    return ("foundation", suit)

        for i in range(7):
            tx, ty = self.positions["tableau"][i]
            if tx - 4 <= x <= tx + self.card_w + 4 and y >= ty - 4:
                if src[0] == "tableau" and src[1] == i:
                    continue
                pile = self.tableau[i]
                if pile and not pile[-1].face_up:
                    continue
                if pile:
                    if self._can_stack(cards[0], pile[-1]):
                        return ("tableau", i)
                else:
                    if cards[0].rank == 13:
                        return ("tableau", i)
        return None

    # --------------------------------------------------------------- rules
    @staticmethod
    def _can_stack(card, target):
        return card.rank == target.rank - 1 and card.color != target.color

    def _can_foundation(self, card, suit):
        return card.suit == suit and card.rank == len(self.foundations[suit]) + 1

    def _flip_top(self, column):
        pile = self.tableau[column]
        if pile and not pile[-1].face_up:
            pile[-1].face_up = True

    # ------------------------------------------------------------ actions
    def on_press(self, event):
        if self.finished:
            return
        self.mouse = (event.x, event.y)

        hit = self.hit_test(event.x, event.y)
        if not hit:
            self.drag = None
            return

        rect, info = hit
        kind = info[0]

        if kind == "stock":
            self.draw_from_stock()
            return

        if kind == "waste":
            index = info[1]
            if index != len(self.waste) - 1:
                return
            self._start_drag(rect, event, ("waste", index),
                             [self.waste[index]])
        elif kind == "foundation":
            suit = info[1]
            pile = self.foundations[suit]
            if not pile:
                return
            self._start_drag(rect, event, ("foundation", suit), [pile[-1]])
        elif kind == "tableau":
            column, index = info[1], info[2]
            pile = self.tableau[column]
            if not pile[index].face_up:
                return
            self._start_drag(rect, event, ("tableau", column, index),
                             pile[index:])

    def _start_drag(self, rect, event, src, cards):
        x1, y1, _x2, _y2 = rect
        self.drag = {
            "src": src,
            "cards": cards,
            "x": x1,
            "y": y1,
            "ox": event.x - x1,
            "oy": event.y - y1,
        }
        self.redraw()

    def on_motion(self, event):
        self.mouse = (event.x, event.y)
        if not self.drag:
            return
        self.drag["x"] = event.x - self.drag["ox"]
        self.drag["y"] = event.y - self.drag["oy"]
        self.redraw()

    def on_release(self, event):
        self.mouse = (event.x, event.y)
        drag = self.drag
        if not drag:
            return
        target = self.find_drop(event.x, event.y)
        self.drag = None
        if target and self._move(drag["src"], target, drag["cards"]):
            self.redraw()
        else:
            self.redraw()

    def on_double_click(self, event):
        if self.finished:
            return
        self.drag = None
        self._auto_move_at(event.x, event.y)
        self.redraw()

    def on_right_click(self, event):
        if self.finished:
            return
        self.drag = None
        self._auto_move_at(event.x, event.y)
        self.redraw()

    def _auto_move_at(self, x, y):
        hit = self.hit_test(x, y)
        if not hit:
            return False
        _rect, info = hit
        kind = info[0]
        if kind == "waste":
            index = info[1]
            if index == len(self.waste) - 1:
                return self._try_foundation(("waste", index), self.waste[index])
        elif kind == "tableau":
            column, index = info[1], info[2]
            pile = self.tableau[column]
            if index == len(pile) - 1 and pile[index].face_up:
                return self._try_foundation(("tableau", column, index), pile[index])
        return False

    def _try_foundation(self, src, card):
        for suit in SUITS:
            if self._can_foundation(card, suit):
                return self._move(src, ("foundation", suit), [card])
        return False

    def draw_from_stock(self):
        if self.finished:
            return
        if not self.stock:
            if not self.waste:
                return
            self._push_undo()
            while self.waste:
                card = self.waste.pop()
                card.face_up = False
                self.stock.append(card)
            self.moves += 1
            self.update_info()
            self.redraw()
            return

        self._push_undo()
        for _ in range(min(self.draw_count, len(self.stock))):
            card = self.stock.pop()
            card.face_up = True
            self.waste.append(card)
        self.moves += 1
        self.update_info()
        self.redraw()

    def _move(self, src, dst, cards):
        self._push_undo()

        kind = src[0]
        if kind == "waste":
            self.waste.pop()
        elif kind == "foundation":
            self.foundations[src[1]].pop()
        elif kind == "tableau":
            column, index = src[1], src[2]
            self.tableau[column] = self.tableau[column][:index]
            self._flip_top(column)

        if dst[0] == "foundation":
            self.foundations[dst[1]].append(cards[0])
        else:
            self.tableau[dst[1]].extend(cards)

        self.moves += 1
        self.update_info()
        self._check_win()
        return True

    def _check_win(self):
        if all(len(self.foundations[suit]) == 13 for suit in SUITS):
            self.finished = True
            self.root.after(250, self._show_win)

    def _show_win(self):
        again = messagebox.askyesno(
            "Победа!",
            "Поздравляем, пасьянс собран!\n\nНачать новую игру?",
            parent=self.root,
        )
        if again:
            self.new_game()


def main():
    root = tk.Tk()
    SolitaireApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
