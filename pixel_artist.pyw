"""
Пиксель-художник: авторисовка на холсте игры (64x64) в окне поверх всех окон.

Установка:  pip install pyautogui pillow pynput
Запуск:     двойной клик по файлу .pyw
Клавиши:    F7 - пауза/продолжить, ESC или F8 - стоп (или мышь в угол экрана).

Перед рисованием: кисть 1 пикс., английская раскладка,
окно программы не закрывает холст и поле Hex.
"""
import ctypes
import math
import queue
import threading
import time
import tkinter as tk
from collections import Counter
from tkinter import filedialog

import pyautogui
from PIL import Image, ImageTk
from pynput import keyboard

N = 64
TOLERANCE = 24
MAX_PASSES = 6
WHITE = (255, 255, 255)
WHITE_KEY = -2
# надёжная скорость рисования
PROF = dict(tick=0.015, cps=2, settle=0.06, release=0.06)

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = True
STOP = threading.Event()
PAUSE = threading.Event()
LOG = queue.Queue()
SHOT = threading.Event()  # идёт скриншот: призрак должен быть скрыт


class Stopped(Exception):
    pass


def log(text):
    LOG.put(text)


def check_stop():
    if STOP.is_set():
        pyautogui.mouseUp()
        raise Stopped()


def wait_pause():
    """Ждёт, пока стоит пауза. True, если пауза была."""
    check_stop()
    paused = PAUSE.is_set()
    while PAUSE.is_set():
        time.sleep(0.1)
        check_stop()
    return paused


# ---------- картинка ----------

def prepare(path, mode, ncolors):
    img = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    img = Image.alpha_composite(bg, img).convert("RGB")

    if mode == "2":
        s = min(img.size)
        l, t = (img.width - s) // 2, (img.height - s) // 2
        img = img.crop((l, t, l + s, t + s)).resize((N, N), Image.LANCZOS)
    elif mode == "3":
        img = img.resize((N, N), Image.LANCZOS)
    else:
        scale = min(N / img.width, N / img.height)
        nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
        small = img.resize((nw, nh), Image.LANCZOS)
        img = Image.new("RGB", (N, N), (255, 255, 255))
        img.paste(small, ((N - nw) // 2, (N - nh) // 2))

    q = img.quantize(colors=ncolors, method=Image.MEDIANCUT, dither=Image.NONE)
    pal = q.getpalette()[: ncolors * 3]
    colors = [tuple(pal[i:i + 3]) for i in range(0, len(pal), 3)]
    return q, colors


# ---------- выбор цвета (проверенный цикл) ----------

def tap(key, hold=0.04, gap=0.06):
    pyautogui.keyDown(key)
    time.sleep(hold)
    pyautogui.keyUp(key)
    time.sleep(gap)


def type_hash():
    pyautogui.keyDown("shift")
    time.sleep(0.08)
    tap("3", hold=0.05, gap=0.08)
    pyautogui.keyUp("shift")
    time.sleep(0.08)


def set_color(hex_xy, rgb, method="type"):
    """method: "type" - быстрый набор, "safe" - старый цикл."""
    wait_pause()
    if method == "safe":
        set_color_safe(hex_xy, rgb)
        return
    text = "#{:02X}{:02X}{:02X}FF".format(*rgb)
    pyautogui.moveTo(*hex_xy)
    time.sleep(0.03)
    pyautogui.mouseDown()
    time.sleep(0.03)
    pyautogui.mouseUp()
    time.sleep(0.05)          # поле получает фокус
    for _ in range(9):        # стираем старый код
        tap("backspace", hold=0.02, gap=0.02)
    time.sleep(0.03)
    pyautogui.keyDown("shift")
    time.sleep(0.02)
    tap("3", hold=0.02, gap=0.01)
    pyautogui.keyUp("shift")
    time.sleep(0.01)
    for ch in text[1:].lower():
        tap(ch, hold=0.015, gap=0.015)
    time.sleep(0.02)
    tap("enter", hold=0.03, gap=0.08)


def set_color_safe(hex_xy, rgb):
    """Прежний медленный цикл - для ремонта и как запасной вариант."""
    check_stop()
    digits = "{:02X}{:02X}{:02X}FF".format(*rgb)
    pyautogui.moveTo(*hex_xy)
    time.sleep(0.15)
    pyautogui.mouseDown()
    time.sleep(0.06)
    pyautogui.mouseUp()
    time.sleep(0.25)
    for _ in range(9):
        tap("backspace", hold=0.04, gap=0.05)
    time.sleep(0.1)
    type_hash()
    for ch in digits.lower():
        tap(ch, hold=0.03, gap=0.04)
    time.sleep(0.15)
    tap("enter", hold=0.06, gap=0.3)


# ---------- планирование штрихов ----------

def build_plan(G, order, bg_idx, colors, orient):
    """order - порядок цветов. Клетка "проходима", если её цвет будет закрашен позже."""
    rank = {c: i for i, c in enumerate(order)}
    plan, strokes = [], 0
    for r, c in enumerate(order):
        if c == bg_idx and r == 0:
            continue  # холст и так белый
        runs = []
        for line in range(N):
            cells = [G[line][p] if orient == "h" else G[p][line] for p in range(N)]
            needed = [p for p in range(N) if cells[p] == c]
            if not needed:
                continue
            start = prev = needed[0]
            line_runs = []
            for p in needed[1:]:
                if all(rank[cells[t]] > r for t in range(prev + 1, p)):
                    prev = p
                else:
                    line_runs.append((line, start, prev))
                    start = prev = p
            line_runs.append((line, start, prev))
            if line % 2 == 1:  # змейка
                line_runs = [(l, b, a) for (l, a, b) in reversed(line_runs)]
            runs += line_runs
        if runs:
            rgb = WHITE if c == bg_idx else colors[c]
            plan.append((rgb, runs, orient))
            strokes += len(runs)
    return plan, strokes


def best_plan(G, colors, bg_idx):
    cnt = Counter(v for row in G for v in row)
    by_area = sorted(cnt, key=lambda c: -cnt[c])
    cands = [by_area]
    if bg_idx in cnt:  # вариант: белый (родной цвет холста) идёт первым и бесплатно
        cands.append([bg_idx] + [c for c in by_area if c != bg_idx])
    best = None
    for order in cands:
        for orient in ("h", "v"):
            plan, strokes = build_plan(G, order, bg_idx, colors, orient)
            cost = strokes + 8 * len(plan)
            if best is None or cost < best[0]:
                best = (cost, plan, strokes)
    return best[1], best[2]


def exact_plan(missing, colors):
    """План ремонта: только конкретные клетки, без перекрытий. Белый первым."""
    plan, strokes = [], 0
    for key in sorted(missing, key=lambda k: k != WHITE_KEY):
        rgb = WHITE if key == WHITE_KEY else colors[key]
        by_y = {}
        for (x, y) in missing[key]:
            by_y.setdefault(y, []).append(x)
        runs = []
        for y in sorted(by_y):
            xs = sorted(by_y[y])
            a = prev = xs[0]
            for x in xs[1:]:
                if x == prev + 1:
                    prev = x
                else:
                    runs.append((y, a, prev))
                    a = prev = x
            runs.append((y, a, prev))
        plan.append((rgb, runs, "h"))
        strokes += len(runs)
    return plan, strokes


# ---------- рисование ----------

def stroke(p1, p2, ncells, prof):
    pyautogui.mouseUp()  # страховка
    time.sleep(prof["release"])
    pyautogui.moveTo(round(p1[0]), round(p1[1]))
    time.sleep(prof["settle"])
    pyautogui.mouseDown()
    time.sleep(prof["settle"])
    if ncells > 0:
        steps = max(1, math.ceil(ncells / prof["cps"]))
        for i in range(1, steps + 1):
            check_stop()
            t = i / steps
            pyautogui.moveTo(round(p1[0] + (p2[0] - p1[0]) * t),
                             round(p1[1] + (p2[1] - p1[1]) * t))
            time.sleep(prof["tick"])
    time.sleep(prof["tick"] * 2)
    pyautogui.mouseUp()
    time.sleep(prof["release"])
    pyautogui.mouseUp()


def run_plan(plan, hex_xy, x1, y1, cw, ch, hex_method):
    total = sum(len(r) for _, r, _ in plan)
    done = 0
    for rgb, runs, orient in plan:
        set_color(hex_xy, rgb, hex_method)
        for (line, a, b) in runs:
            if wait_pause():  # за время паузы цвет могли сменить
                set_color(hex_xy, rgb, hex_method)
            if orient == "h":
                y = y1 + (line + 0.5) * ch
                p1, p2 = (x1 + (a + 0.5) * cw, y), (x1 + (b + 0.5) * cw, y)
            else:
                x = x1 + (line + 0.5) * cw
                p1, p2 = (x, y1 + (a + 0.5) * ch), (x, y1 + (b + 0.5) * ch)
            stroke(p1, p2, abs(b - a), PROF)
            done += 1
            if done % 50 == 0 or done == total:
                log(f"Штрихов: {done} из {total}")


def find_missing(G, bg_idx, colors, shot, cw, ch):
    missing, bad = {}, 0
    for y in range(N):
        for x in range(N):
            idx = G[y][x]
            is_bg = idx == bg_idx
            expected = WHITE if is_bg else colors[idx]
            key = WHITE_KEY if is_bg else idx
            got = shot.getpixel((int((x + 0.5) * cw), int((y + 0.5) * ch)))[:3]
            if max(abs(a - b) for a, b in zip(got, expected)) > TOLERANCE:
                missing.setdefault(key, []).append((x, y))
                bad += 1
    return missing, bad, N * N


def draw(job, cal):
    G, colors, bg_idx, plan, hex_method = job
    x1, y1, x2, y2, hex_xy = cal
    w, h = x2 - x1, y2 - y1
    cw, ch = w / N, h / N
    try:
        log("Старт через 5 секунд, переключись на игру.")
        for _ in range(50):
            check_stop()
            time.sleep(0.1)
        wait_pause()
        log("Рисую...")
        run_plan(plan, hex_xy, x1, y1, cw, ch, hex_method)
        for attempt in range(1, MAX_PASSES + 1):
            wait_pause()
            SHOT.set()
            time.sleep(1.5)
            wait_pause()
            shot = pyautogui.screenshot(region=(x1, y1, w, h))
            SHOT.clear()
            missing, bad, total = find_missing(G, bg_idx, colors, shot, cw, ch)
            log(f"Проверка {attempt}: не совпало {bad} из {total}")
            if bad == 0:
                break
            if attempt == 1 and bad > total * 0.5:
                log("Слишком много расхождений. Проверь калибровку и масштаб экрана.")
                break
            rplan, _ = exact_plan(missing, colors)
            run_plan(rplan, hex_xy, x1, y1, cw, ch, "safe")
        log("Готово!")
    except Stopped:
        log("Остановлено.")
    except pyautogui.FailSafeException:
        pyautogui.mouseUp()
        log("Остановлено: мышь в углу экрана.")
    except Exception as e:
        pyautogui.mouseUp()
        log(f"Ошибка: {e}")


# ---------- призрак ----------

class Ghost:
    """Полупрозрачная картинка поверх холста, клики проходят сквозь неё."""

    def __init__(self, root, image, x, y, w, h):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.attributes("-alpha", 0.0)
        self.win.attributes("-topmost", True)
        self.photo = ImageTk.PhotoImage(image.resize((w, h), Image.NEAREST), master=self.win)
        tk.Label(self.win, image=self.photo, bd=0).pack()
        self.win.update_idletasks()
        try:
            self.click_through()
        except Exception:
            self.win.destroy()  # без пропуска кликов призрак помешал бы рисовать
            raise

    def click_through(self):
        user32 = ctypes.windll.user32
        hwnd = int(self.win.wm_frame(), 16)
        style = user32.GetWindowLongW(hwnd, -20)
        # layered, transparent, noactivate, toolwindow
        user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x08000000 | 0x80)
        if not user32.GetWindowLongW(hwnd, -20) & 0x20:
            raise OSError("не удалось включить пропуск кликов")

    def show(self, alpha):
        self.win.attributes("-alpha", alpha)

    def close(self):
        self.win.destroy()


# ---------- окно ----------

BG, CARD, INK, MUTED = "#F3F6FB", "#FFFFFF", "#1F2A44", "#6B7794"
LINE, ACCENT, SOFT = "#D9E0EE", "#3D6BE5", "#E6EDFC"
FONT = ("Segoe UI", 10)


class App:
    def __init__(self, root):
        self.root = root
        self.path = None
        self.cal = None
        self.cal_points = None  # список точек во время калибровки
        self.worker = None
        self.ghost = None

        root.title("Пиксель-художник")
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        self.k = root.winfo_fpixels("1i") / 96  # масштаб экрана

        stripe = tk.Canvas(root, height=self.px(6), width=self.px(340), bg=BG, highlightthickness=0)
        stripe.pack(fill="x")
        hues = ["#FF8A80", "#FFB74D", "#FFE082", "#AED581", "#4DD0C4", "#64B5F6", "#9FA8DA", "#CE93D8"]
        for i in range(32):
            stripe.create_rectangle(i * self.px(12), 0, (i + 1) * self.px(12), self.px(6),
                                    fill=hues[i % 8], width=0)

        tk.Label(root, text="Пиксель-художник", bg=BG, fg=INK,
                 font=("Segoe UI Semibold", 15)).pack(anchor="w", padx=14, pady=(8, 0))
        self.status = tk.Label(root, text="Выбери картинку", bg=BG, fg=MUTED, font=FONT)
        self.status.pack(anchor="w", padx=14)

        card = self.card()
        self.button(card, "Выбрать картинку", self.choose).pack(fill="x")
        self.preview = tk.Label(card, bg=SOFT)
        self.colors_var = tk.StringVar(value="10")
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(8, 2))
        tk.Label(row, text="Цветов (2–20)", bg=CARD, fg=INK, font=FONT).pack(side="left")
        tk.Spinbox(row, from_=2, to=20, textvariable=self.colors_var, width=4, font=FONT,
                   relief="solid", bd=1).pack(side="right")
        self.mode = self.choice(card, "Картинка", [("Вписать", "1"), ("Обрезать", "2"), ("Растянуть", "3")])
        self.hex = self.choice(card, "Ввод HEX", [("Быстрый набор", "type"), ("Старый", "safe")])
        self.ghost_on = tk.BooleanVar(value=True)
        self.ghost_alpha = tk.IntVar(value=35)
        tk.Checkbutton(card, text="Призрак поверх холста", variable=self.ghost_on, bg=CARD, fg=INK,
                       activebackground=CARD, font=FONT).pack(anchor="w", pady=(8, 0))
        tk.Scale(card, from_=10, to=80, orient="horizontal", variable=self.ghost_alpha,
                 label="Яркость призрака, %", bg=CARD, fg=MUTED, troughcolor=SOFT,
                 highlightthickness=0, bd=0, font=("Segoe UI", 9)).pack(fill="x")

        card = self.card()
        self.button(card, "Откалибровать", self.calibrate).pack(fill="x", pady=(0, 6))
        self.button(card, "Предпросмотр", self.show_preview).pack(fill="x", pady=(0, 6))
        self.button(card, "Начать рисовать", self.start, main=True).pack(fill="x")

        card = self.card()
        self.console = tk.Text(card, height=8, width=38, bg=CARD, fg=INK, bd=0, wrap="word",
                               font=("Consolas", 9), state="disabled")
        self.console.pack(fill="x")
        tk.Label(root, text="F7 пауза, ESC или F8 стоп", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(pady=(0, 8))

        self.place()
        keyboard.Listener(on_press=self.on_key, daemon=True).start()
        self.poll()

    def px(self, v):
        return round(v * self.k)

    def card(self):
        f = tk.Frame(self.root, bg=CARD, highlightbackground=LINE, highlightthickness=1, padx=10, pady=8)
        f.pack(fill="x", padx=12, pady=5)
        return f

    def button(self, parent, text, command, main=False):
        return tk.Button(parent, text=text, command=command, font=FONT, relief="flat", bd=0,
                         cursor="hand2", pady=4, takefocus=0,
                         bg=ACCENT if main else SOFT, fg="white" if main else INK,
                         activebackground="#2F57C4" if main else LINE,
                         activeforeground="white" if main else INK)

    def choice(self, parent, title, options):
        var = tk.StringVar(value=options[0][1])
        tk.Label(parent, text=title, bg=CARD, fg=MUTED, font=FONT).pack(anchor="w", pady=(4, 0))
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x")
        for text, value in options:
            tk.Radiobutton(row, text=text, value=value, variable=var, indicatoron=False, font=FONT,
                           relief="flat", bd=0, bg=BG, fg=INK, selectcolor=SOFT, pady=3,
                           activebackground=LINE).pack(side="left", expand=True, fill="x", padx=1)
        return var

    def place(self):
        """Правый верхний угол."""
        self.root.update_idletasks()
        x = self.root.winfo_screenwidth() - self.root.winfo_reqwidth() - self.px(12)
        self.root.geometry(f"+{max(0, x)}+0")

    def covers(self, x, y):
        r = self.root
        return (r.winfo_x() <= x <= r.winfo_rootx() + r.winfo_width()
                and r.winfo_y() <= y <= r.winfo_rooty() + r.winfo_height())

    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def choose(self):
        path = filedialog.askopenfilename(
            parent=self.root, filetypes=[("Картинки", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("Все файлы", "*.*")])
        if path:
            self.path = path
            self.show_preview()

    def make_job(self):
        if not self.path:
            log("Сначала выбери картинку.")
            return None
        try:
            n = max(2, min(20, int(self.colors_var.get() or 10)))
            q, colors = prepare(self.path, self.mode.get(), n)
        except Exception as e:
            log(f"Ошибка: {e}")
            return None
        px = q.load()
        G = [[px[x, y] for x in range(N)] for y in range(N)]
        light = max(range(len(colors)), key=lambda i: sum(colors[i]))
        bg_idx = light if min(colors[light]) > 230 else -1
        plan, strokes = best_plan(G, colors, bg_idx)
        hm = self.hex.get()
        sec = strokes * (PROF["release"] * 2 + PROF["settle"] * 2 + PROF["tick"] * 8)
        sec += len(plan) * (0.9 if hm == "type" else 2.7)
        self.picture = q.convert("RGB")
        self.photo = ImageTk.PhotoImage(q.convert("RGB").resize((self.px(128), self.px(128)), Image.NEAREST))
        self.preview.config(image=self.photo)
        self.preview.pack(pady=(8, 0), after=self.preview.master.winfo_children()[0])
        log(f"План: {len(plan)} цветов, {strokes} штрихов, около {sec / 60:.1f} мин.")
        return G, colors, bg_idx, plan, hm

    def show_preview(self):
        if self.make_job():
            self.status.config(text="Картинка готова")

    def calibrate(self):
        if self.busy():
            return
        self.cal_points = []
        log("Наведи мышь на ЛЕВЫЙ ВЕРХНИЙ угол холста и нажми Enter.")

    def add_point(self, x, y):
        if self.cal_points is None:
            return
        self.cal_points.append((x, y))
        n = len(self.cal_points)
        if n == 1:
            log("Теперь на ПРАВЫЙ НИЖНИЙ угол холста и Enter.")
        elif n == 2:
            log("Теперь на поле Hex и Enter.")
        else:
            (x1, y1), (x2, y2), hex_xy = self.cal_points
            self.cal_points = None
            if x2 - x1 < N or y2 - y1 < N:
                log("Углы указаны неверно, откалибруй ещё раз.")
                return
            self.cal = (x1, y1, x2, y2, hex_xy)
            log("Калибровка сохранена.")

    def start(self):
        if self.busy():
            return
        if not self.cal:
            log("Сначала откалибруй холст.")
            return
        x1, y1, x2, y2, hex_xy = self.cal
        r = self.root
        overlap = (r.winfo_x() < x2 and r.winfo_rootx() + r.winfo_width() > x1
                   and r.winfo_y() < y2 and r.winfo_rooty() + r.winfo_height() > y1)
        if overlap or self.covers(*hex_xy):
            log("Окно закрывает холст или поле Hex. Отодвинь игру или это окно.")
            return
        job = self.make_job()
        if not job:
            return
        STOP.clear()
        PAUSE.clear()
        self.cal_points = None
        self.close_ghost()
        SHOT.clear()
        try:
            self.ghost = Ghost(r, self.picture, x1, y1, x2 - x1, y2 - y1)
        except Exception as e:
            log(f"Призрак недоступен: {e}")
        self.worker = threading.Thread(target=draw, args=(job, self.cal), daemon=True)
        self.worker.start()

    def close_ghost(self):
        if self.ghost:
            self.ghost.close()
            self.ghost = None

    def on_key(self, key):
        """Вызывается из потока клавиатуры: сам tkinter здесь не трогаем."""
        if key in (keyboard.Key.esc, keyboard.Key.f8):
            STOP.set()
        elif key == keyboard.Key.f7 and self.busy():
            if PAUSE.is_set():
                PAUSE.clear()
                log("Продолжаю.")
            else:
                PAUSE.set()
                log("Пауза. F7 - продолжить.")
        elif key == keyboard.Key.enter and self.cal_points is not None:
            p = pyautogui.position()
            LOG.put((p.x, p.y))

    def poll(self):
        while not LOG.empty():
            item = LOG.get()
            if isinstance(item, tuple):
                self.add_point(*item)
                continue
            self.console.config(state="normal")
            self.console.insert("end", item + "\n")
            self.console.see("end")
            self.console.config(state="disabled")
        if self.ghost:
            if not self.busy():
                self.close_ghost()
            else:
                visible = self.ghost_on.get() and not (PAUSE.is_set() or STOP.is_set() or SHOT.is_set())
                self.ghost.show(self.ghost_alpha.get() / 100 if visible else 0.0)
        if self.busy():
            self.status.config(text="На паузе" if PAUSE.is_set() else "Рисую")
        elif self.status.cget("text") in ("На паузе", "Рисую"):
            self.status.config(text="Картинка готова")
        self.root.after(100, self.poll)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
