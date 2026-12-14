"""Łapacz UID: przytrzymaj klawisz, naceluj koło na napis gracza – łapie na bieżąco (wszystkie kolory) i pokazuje ptaszek ✓."""
import ctypes, io, json, math, os, queue, re, shutil, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageGrab, ImageOps
except ImportError:
    Image = None

DEFAULT = {"on": True, "key": "MouseX1", "dx": 0, "dy": 0, "r": 210, "auto": "none", "tess": ""}
HUD_TTL = 30.0  # czas (w sekundach), po którym kafelek UID znika z nakładki

# nazwa klawisza -> kod Windows
KEYS = {"MouseMiddle": 4, "MouseX1": 5, "MouseX2": 6, "Backspace": 8, "Tab": 9, "Pause": 0x13,
        "CapsLock": 0x14, "Alt": 0x12, "Space": 0x20, "PageUp": 0x21, "PageDown": 0x22, "End": 0x23,
        "Home": 0x24, "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28, "Insert": 0x2D,
        "Delete": 0x2E, "NumpadMultiply": 0x6A, "NumpadAdd": 0x6B, "NumpadSubtract": 0x6D,
        "NumpadDecimal": 0x6E, "NumpadDivide": 0x6F, "NumLock": 0x90, "ScrollLock": 0x91,
        "LShift": 0xA0, "RShift": 0xA1, "LCtrl": 0xA2, "RCtrl": 0xA3, "LAlt": 0xA4, "RAlt": 0xA5,
        "Semicolon": 0xBA, "Equals": 0xBB, "Comma": 0xBC, "Minus": 0xBD, "Period": 0xBE,
        "Slash": 0xBF, "Tilde": 0xC0, "BracketLeft": 0xDB, "Backslash": 0xDC, "BracketRight": 0xDD,
        "Quote": 0xDE}
KEYS.update({f"F{i}": 0x6F + i for i in range(1, 25)})
KEYS.update({f"Numpad{i}": 0x60 + i for i in range(10)})
KEYS.update({c: ord(c) for c in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"})

L = "A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż"
NICK = re.compile(rf"^[{L}][{L}'\-]{{1,24}}(?: [{L}][{L}'\-]{{1,24}})?$")
HP = re.compile(r"(?:HP|ARM|FRAC|FAM)\W*\d+", re.I)
UID = re.compile(r"#\s*(\d{1,7})(?!\d)")
INLINE_PLAYER = re.compile(
    rf"#\s*(\d{{1,7}})\s+([{L}][{L}'\-]+(?:\s+[{L}][{L}'\-]+)?)(?=\s+(?:HP|ARM|FRAC|FAM)\b|\s*$)",
    re.I,
)
TRANS = "#010203"

_edit = threading.Event()


def find_tesseract(custom=""):
    local = os.environ.get("LOCALAPPDATA", "")
    for p in (custom, shutil.which("tesseract"),
              r"C:\Program Files\Tesseract-OCR\tesseract.exe",
              os.path.join(local, r"Programs\Tesseract-OCR\tesseract.exe")):
        if p and os.path.isfile(p):
            return p
    return None


def status(cfg):
    if Image is None:
        return "Brakuje biblioteki Pillow (pip install pillow)."
    if not find_tesseract(cfg.get("tess", "")):
        return "Nie znaleziono Tesseract OCR. Zainstaluj go lub podaj ścieżkę."
    return "Gotowy."


VARIANTS = (
    ("bright_local", 3, 36, 12),
    ("bright_local", 4, 38, 16),
    ("bright", 3, 155, 0),
    ("sat_local", 3, 28, 12),
    ("local", 3, 38, 12),
    ("white", 3, 165, 0),
)


def prepare(img, variant):
    """Zamienia jasny lub kolorowy napis z czarną obwódką na wyraźny czarny tekst na białym tle."""
    method, scale, limit, blur = VARIANTS[variant]
    rgb = img.convert("RGB")
    r, g, b = rgb.split()

    if method == "white":
        base = ImageChops.darker(ImageChops.darker(r, g), b)
    elif method in ("bright", "bright_local"):
        base = ImageChops.lighter(ImageChops.lighter(r, g), b)
    elif method == "sat_local":
        hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
        lo = ImageChops.darker(ImageChops.darker(r, g), b)
        sat = ImageChops.subtract(hi, lo)
        base = ImageChops.lighter(sat, hi.point(lambda p: int(p * 0.75)))
    else:
        base = rgb.convert("L")

    gray = base.resize((base.width * scale, base.height * scale), Image.BICUBIC)
    if method.endswith("local"):
        gray = ImageChops.subtract(gray, gray.filter(ImageFilter.GaussianBlur(blur)))
    elif blur:
        gray = gray.filter(ImageFilter.GaussianBlur(blur))
    return gray.point(lambda p: 0 if p > limit else 255)


def judge(reads):
    """reads: lista (wariant, uid, nick). Pewne = ten sam wynik z 2 różnych wariantów lub wyraźny lider."""
    votes = {}
    for variant, uid, nick in reads:
        if uid and nick:
            votes.setdefault((uid, nick), set()).add(variant)
    ranked = sorted(votes, key=lambda pair: -len(votes[pair]))
    uids = list(dict.fromkeys(r[1] for r in reads if r[1]))
    nicks = list(dict.fromkeys(r[2] for r in reads if r[2]))
    if ranked and len(votes[ranked[0]]) >= 2:
        best = ranked[0]
        if all(len(votes[best]) >= 2 * len(votes[p]) and (len(votes[p]) < 2 or p[0] == best[0])
               for p in ranked[1:]):
            return True, [best[0]], [best[1]]
    uids.sort(key=lambda u: (-sum(r[1] == u for r in reads), -len(u)))
    nicks.sort(key=lambda n: -sum(r[2] == n for r in reads))
    return False, uids, nicks


def ocr_lines(img, exe):
    data = io.BytesIO()
    img.save(data, "PNG")
    out = subprocess.run([exe, "stdin", "stdout", "--psm", "6", "tsv"], input=data.getvalue(),
                         capture_output=True, timeout=8,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    words = []
    for row in out.stdout.decode("utf-8", "ignore").splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[0] == "5" and c[11].strip():
            x, y, w, h = map(int, c[6:10])
            words.append((x, y, x + w, y + h, c[11].strip()))
    lines = []
    for x0, y0, x1, y1, t in sorted(words):
        for ln in lines:
            h = max(1, ln[3] - ln[1])
            if abs((y0 + y1) - (ln[1] + ln[3])) < h * 1.15 and x0 - ln[2] < 3.0 * h:
                ln[1], ln[2], ln[3] = min(ln[1], y0), max(ln[2], x1), max(ln[3], y1)
                ln[4] += " " + t
                break
        else:
            lines.append([x0, y0, x1, y1, t])
    return lines


def _clean_nick(raw):
    cleaned = re.sub(rf"^[^{L}]+|[^{L}]+$", "", raw)
    cleaned = " ".join(cleaned.split())
    if cleaned.upper() in ("HP", "ARM", "FRAC", "FAM", "VC"):
        return ""
    return cleaned if NICK.match(cleaned) else ""


def parse(lines, size):
    """Zwraca (uid, nick) z układu jednolinijkowego (#UID Nick HP...) lub wieloliniowego (#UID / Nick / HP...)."""
    found = []

    for ln in lines:
        m = INLINE_PLAYER.search(ln[4])
        if m:
            cx, cy = (ln[0] + ln[2]) / 2, (ln[1] + ln[3]) / 2
            uid_val = m.group(1)
            nick_val = _clean_nick(m.group(2))
            if uid_val and nick_val:
                dist = math.hypot(cx - size[0] / 2, cy - size[1] / 2)
                found.append((dist, uid_val, nick_val))

    for hp in [l for l in lines if HP.search(l[4])]:
        if INLINE_PLAYER.search(hp[4]):
            continue
        cx, h = (hp[0] + hp[2]) / 2, max(1, hp[3] - hp[1])
        above = sorted((l for l in lines if l[3] <= hp[1] + h / 2 and l is not hp
                        and l[0] - h * 2.0 < cx < l[2] + h * 2.0 and hp[1] - l[1] < 5.0 * h),
                       key=lambda l: -l[1])
        if not above:
            continue

        m_top = re.search(rf"#\s*(\d{{1,7}})\s+([{L}][{L}'\-]+(?:\s+[{L}][{L}'\-]+)?)", above[0][4])
        if m_top:
            uid_val = m_top.group(1)
            nick_val = _clean_nick(m_top.group(2))
            if uid_val and nick_val:
                dist = math.hypot(cx - size[0] / 2, hp[1] - size[1] / 2)
                found.append((dist, uid_val, nick_val))
                continue

        if len(above) < 2:
            continue
        nick_val = _clean_nick(above[0][4])
        uid_m = UID.search(above[1][4])
        uid_val = uid_m.group(1) if uid_m else ""
        if uid_val or nick_val:
            dist = math.hypot(cx - size[0] / 2, hp[1] - size[1] / 2)
            found.append((dist, uid_val, nick_val))

    return min(found)[1:] if found else ("", "")


class Catcher:
    def __init__(self, get_cfg, set_cfg, copy, allowed, folder, log):
        self.get_cfg, self.set_cfg, self.copy = get_cfg, set_cfg, copy
        self.allowed, self.log = allowed, log
        self.history_file = os.path.join(str(folder), "uid_history.json")
        self.results = queue.Queue()
        self.ring = self.editor = None
        self.held = False
        self.ocr_active = False
        self.fail_until = 0
        self.best = None
        self.folder = str(folder)
        self.acc, self.bg = "#ff2d6a", "#140b10"
        self.mtime = self.checked = self.best_until = 0
        self.last = {}
        self.note, self.note_until = "", 0
        self.scanned, self.copied = 0, ("", 0)
        self.hud_until = 0.0

        self.session_locked = False
        self.locked_uid = ""
        self.locked_nick = ""
        self.check_until = 0.0
        self.check_start = 0.0
        self.next_grab_at = 0.0
        self.last_grab_ts = 0.0

    def load_json(self, name, default):
        try:
            with open(os.path.join(self.folder, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    # ---------- kolory z nakładki ----------
    def colors(self):
        try:
            mtime = os.path.getmtime(os.path.join(self.folder, "binds.json"))
        except OSError:
            return False
        if mtime == self.mtime:
            return False
        self.mtime = mtime
        hud = self.load_json("binds.json", {}).get("hudcfg", {})
        new = (hud.get("acc", self.acc), hud.get("bg", self.bg))
        changed, (self.acc, self.bg) = new != (self.acc, self.bg), new
        return changed

    def copy_value(self, key):
        if self.last.get(key) and time.time() < self.hud_until:
            self.copy(self.last[key])
            now = time.time()
            self.note, self.note_until = "✓ skopiowano", now + 1.5
            self.copied = (key, now)
            self.hud_until = max(self.hud_until, now + 5.0)

    def cfg(self):
        return {**DEFAULT, **(self.get_cfg() or {})}

    def down(self, vk):
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)

    def center(self, c):
        return (self.root.winfo_screenwidth() // 2 + c["dx"],
                self.root.winfo_screenheight() // 2 + c["dy"])

    def window(self, w, h, x, y, click_through=False):
        win = self.tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.attributes("-topmost", True)
        win.update_idletasks()
        u = ctypes.windll.user32
        hwnd = u.GetParent(win.winfo_id())
        ex = u.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x80
        if click_through:
            ex |= 0x80000 | 0x20
        u.SetWindowLongW(hwnd, -20, ex)
        return win

    # ---------- koło celownika + ptaszek potwierdzenia ----------
    def show_ring(self):
        self.hide("ring")
        c = self.cfg()
        r, (x, y) = c["r"], self.center(c)
        rx = int(r * 1.45)
        ry = int(r * 0.95)
        w = 2 * rx + 36
        h = 2 * ry + 36
        self.ring = self.window(w, h, x - w // 2, y - h // 2, click_through=True)
        self.ring.attributes("-transparentcolor", TRANS)
        cv = self.tk.Canvas(self.ring, width=w, height=h, bg=TRANS, highlightthickness=0)
        cv.pack()
        box = (18, 18, w - 18, h - 18)
        self.ring_box = box
        self.ring_size = (w, h)
        self.outer_oval = cv.create_oval(*box, outline=self.acc, width=2)
        self.arcs = [
            cv.create_arc(*box, start=a, extent=65, style="arc", width=5, outline=col)
            for a, col in ((0, self.acc), (180, "#ffffff"))
        ]
        cx, cy = w / 2, h / 2
        self.center_dot = cv.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=self.acc, outline="")

        self.check_badge = cv.create_oval(cx - 26, cy - 26, cx + 26, cy + 26,
                                          fill="#16a34a", outline="#ffffff", width=3, state="hidden")
        self.check_mark = cv.create_line(cx - 12, cy + 1, cx - 3, cy + 10, cx + 14, cy - 9,
                                         fill="#ffffff", width=4, capstyle="round", joinstyle="round", state="hidden")
        self.check_label = cv.create_text(cx, cy + 42, text="", fill="#4ade80",
                                          font=("Segoe UI", 12, "bold"), state="hidden")
        self.canvas = cv

    def animate(self):
        if not self.ring or not hasattr(self, "canvas"):
            return
        now = time.time()
        cx, cy = self.ring_size[0] / 2, self.ring_size[1] / 2

        if now < self.check_until:
            t = min(1.0, (now - self.check_start) / 0.22)
            pop = 1.0 + 0.18 * math.sin(t * math.pi)
            rad = 25 * pop
            self.canvas.itemconfigure(self.outer_oval, outline="#4ade80", width=3)
            for arc in self.arcs:
                self.canvas.itemconfigure(arc, state="hidden")
            self.canvas.itemconfigure(self.center_dot, state="hidden")

            self.canvas.coords(self.check_badge, cx - rad, cy - rad, cx + rad, cy + rad)
            self.canvas.itemconfigure(self.check_badge, state="normal")

            s = pop
            self.canvas.coords(
                self.check_mark,
                cx - 11 * s, cy + 1 * s,
                cx - 3 * s, cy + 10 * s,
                cx + 13 * s, cy - 9 * s,
            )
            self.canvas.itemconfigure(self.check_mark, state="normal")

            lbl = f"✓ #{self.locked_uid} {self.locked_nick}".strip()
            self.canvas.itemconfigure(self.check_label, text=lbl, state="normal")
        else:
            angle = (now * 260) % 360
            pulse = 4 + 2 * math.sin(now * 7)
            self.canvas.itemconfigure(self.outer_oval, outline=self.acc, width=2)
            self.canvas.itemconfigure(self.center_dot, state="normal")
            self.canvas.itemconfigure(self.check_badge, state="hidden")
            self.canvas.itemconfigure(self.check_mark, state="hidden")
            self.canvas.itemconfigure(self.check_label, state="hidden")
            for i, arc in enumerate(self.arcs):
                self.canvas.itemconfigure(arc, state="normal", start=angle + i * 180, width=pulse)

    def hide(self, name):
        win = getattr(self, name)
        if win:
            win.destroy()
            setattr(self, name, None)

    # ---------- ustawianie pola ----------
    def open_editor(self):
        self.hide("editor")
        c = self.cfg()
        state = {"r": c["r"], "x": self.center(c)[0], "y": self.center(c)[1]}
        win = self.tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.6)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{sw}x{sh}+0+0")
        cv = self.tk.Canvas(win, bg="#0b0a12", highlightthickness=0, cursor="fleur")
        cv.pack(fill="both", expand=True)

        def draw():
            r, x, y = state["r"], state["x"], state["y"]
            rx, ry = int(r * 1.45), int(r * 0.95)
            cv.delete("all")
            cv.create_oval(x - rx, y - ry, x + rx, y + ry, outline=self.acc, width=4)
            cv.create_text(sw // 2, 40, fill="white", font=("Segoe UI", 16),
                           text="Przeciągnij myszą · kółko = rozmiar · Enter = zapisz · Esc = anuluj")

        def move(e):
            state.update(x=e.x, y=e.y)
            draw()

        def wheel(e):
            state["r"] = max(60, min(420, state["r"] + (10 if e.delta > 0 else -10)))
            draw()

        def save(_):
            self.set_cfg({"dx": state["x"] - sw // 2, "dy": state["y"] - sh // 2, "r": state["r"]})
            self.hide("editor")

        cv.bind("<Button-1>", move)
        cv.bind("<B1-Motion>", move)
        win.bind("<MouseWheel>", wheel)
        win.bind("<Return>", save)
        win.bind("<Escape>", lambda _: self.hide("editor"))
        win.focus_force()
        self.editor = win
        draw()

    # ---------- zrzut obszaru (bez samego pierścienia) ----------
    def grab(self):
        c = self.cfg()
        r, (x, y) = c["r"], self.center(c)
        rx, ry = int(r * 1.45), int(r * 0.95)
        img = ImageGrab.grab(bbox=(x - rx, y - ry, x + rx, y + ry), all_screens=True).convert("RGB")
        pad = 14
        if img.width > pad * 2 and img.height > pad * 2:
            img = img.crop((pad, pad, img.width - pad, img.height - pad))
        return img

    def trigger_live_scan(self):
        if self.ocr_active:
            return
        exe = find_tesseract(self.cfg()["tess"])
        if not exe:
            return
        try:
            shot = self.grab()
        except Exception:
            self.log.exception("Łapacz UID: zrzut na żywo")
            return

        self.ocr_active = True
        self.last_grab_ts = time.time()

        def worker(frame, tesseract_exe):
            try:
                def one(v):
                    img = prepare(frame, v)
                    return (v, *parse(ocr_lines(img, tesseract_exe), img.size))

                with ThreadPoolExecutor(max_workers=4) as pool:
                    reads = list(pool.map(one, range(len(VARIANTS))))
                self.results.put(reads)
            except Exception:
                self.log.exception("Łapacz UID: odczyt na żywo")
                self.results.put([])

        threading.Thread(target=worker, args=(shot, exe), daemon=True).start()

    # ---------- wynik (pokazuje ptaszek na celowniku + aktualizuje moduł HUD na 30s) ----------
    def show_result(self, reads):
        if not reads:
            return
        sure, uids, nicks = judge(reads)
        uid, nick = (uids or [""])[0], (nicks or [""])[0]

        if not (uid and nick) and not (sure and (uid or nick)):
            return

        now = time.time()
        is_new_target = (uid != self.locked_uid or nick != self.locked_nick)

        self.best = (uid, nick) if sure else None
        self.best_until = now + HUD_TTL
        self.fail_until = 0
        self.last = {"uid": uid, "nick": nick, "time": time.strftime("%H:%M"), "unsure": not sure}
        self.scanned = now
        self.hud_until = now + HUD_TTL

        if is_new_target or not self.session_locked:
            self.session_locked = True
            self.locked_uid = uid
            self.locked_nick = nick
            self.check_start = now
            self.check_until = now + 1.35
            self.save_history(uid, nick)
            auto = self.cfg()["auto"]
            if auto != "none":
                self.copy_value(auto)
        else:
            self.check_until = max(self.check_until, now + 0.6)

    def save_history(self, uid, nick):
        if not (uid or nick):
            return
        prev = self.history()
        if prev and prev[0].get("uid") == uid and prev[0].get("nick") == nick:
            return
        items = [{"uid": uid, "nick": nick, "time": time.strftime("%d.%m %H:%M")}] + prev
        with open(self.history_file, "w", encoding="utf-8") as f:
            json.dump(items[:20], f, ensure_ascii=False)

    def history(self):
        try:
            with open(self.history_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    # ---------- pętla ----------
    def tick(self):
        try:
            c = self.cfg()
            if _edit.is_set():
                _edit.clear()
                self.open_editor()

            key_down = self.down(KEYS.get(c["key"], 5))
            pressed = (c["on"] and Image is not None and not self.editor
                       and key_down and self.allowed())

            if pressed and not self.held:
                self.held = True
                self.session_locked = False
                self.locked_uid = ""
                self.locked_nick = ""
                self.check_until = 0.0
                self.next_grab_at = time.time() + 0.05
                self.hud_until = max(self.hud_until, time.time() + HUD_TTL)
                self.show_ring()

            elif self.held and key_down:
                now = time.time()
                self.hud_until = max(self.hud_until, now + HUD_TTL)
                if not self.ocr_active and now >= self.next_grab_at:
                    self.trigger_live_scan()
                    self.next_grab_at = now + 0.22

            elif self.held and not key_down:
                self.held = False
                if not self.session_locked:
                    self.fail_until = time.time() + 2.5
                    self.hud_until = max(self.hud_until, self.fail_until)
                if time.time() < self.check_until:
                    self.root.after(450, lambda: (not self.held) and self.hide("ring"))
                else:
                    self.hide("ring")

            if self.ring:
                self.animate()

            while not self.results.empty():
                self.ocr_active = False
                self.show_result(self.results.get())

            now = time.time()
            if self.best and now < self.best_until:
                if self.down(0x31):
                    self.copy_value("uid")
                elif self.down(0x32):
                    self.copy_value("nick")
            if self.note and now > self.note_until:
                self.note = ""
            if now - self.checked > 0.5:
                self.checked = now
                self.colors()
        except Exception:
            self.log.exception("Łapacz UID")
        self.root.after(25, self.tick)

    def run(self):
        import tkinter
        self.tk = tkinter
        ctypes.windll.user32.SetProcessDPIAware()
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.colors()
        self.tick()
        self.root.mainloop()


_instance = None


def start(get_cfg, set_cfg, copy, allowed, folder, log):
    global _instance
    _instance = Catcher(get_cfg, set_cfg, copy, allowed, folder, log)
    threading.Thread(target=_instance.run, daemon=True, name="uid").start()


def edit_area():
    _edit.set()


def info():
    """Ostatni skan dla modułu nakładki HUD (znika automatycznie po 30s)."""
    if not _instance:
        return {"visible": False}
    now = time.time()
    visible = bool(_instance.held or _instance.ocr_active or now < _instance.hud_until)
    if not visible:
        return {"visible": False}
    out = {**_instance.last, "visible": True, "busy": _instance.ocr_active,
           "scanned": _instance.scanned, "copied": _instance.copied}
    if now < _instance.fail_until:
        out["time"] = "nie odczytano"
    return out


def copy(key):
    """Kliknięcie w nakładce: key to 'uid' albo 'nick'."""
    if _instance:
        _instance.copy_value(key)


def history():
    return _instance.history() if _instance else []