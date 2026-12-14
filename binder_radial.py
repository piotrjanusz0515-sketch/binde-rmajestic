# -*- coding: utf-8 -*-
"""
Binder - Majestic RP (wersja v3.3 - Natywny HUD GDI+ + Asystent AI Gemini)
==========================================================================
Nowości:
- Asystent AI (Gemini) podpięty bezpośrednio pod zakładkę "Baza wiedzy"
- Nowy węzeł w drzewku ("Asystent AI") z czatem i szybkim kopiowaniem/wklejaniem komend
- Nowa pigułka na nakładce HUD ("Asystent AI") otwierająca szybkie okienko nad grą
- Bezpieczne szyfrowanie klucza API przez Windows DPAPI (gemini_key.bin)
"""

import ctypes
import json
import logging
import os
import random
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlparse
import html as html_lib
import re
import urllib.request

if sys.platform != "win32":
    print("Ten binder działa tylko na Windowsie.")
    sys.exit(1)

import keyboard
import webview
import winsound
import uid_catcher
import updater

# Przy każdym wydaniu podbij tę wartość (tag na GitHubie: v + ten numer)
APP_VERSION = "3.4"

try:
    from google import genai
    from google.genai import types
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False

# ============================================================
# BLOKADA WIELOKROTNEGO URUCHOMIENIA (SINGLE INSTANCE)
# ============================================================

_instance_mutex = None


def ensure_single_instance():
    global _instance_mutex
    kernel32 = ctypes.windll.kernel32
    _instance_mutex = kernel32.CreateMutexW(None, False, "Global\\MajesticRP_Binder_Mutex_v3")
    if kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(
            0,
            "Binder jest już uruchomiony w tle!",
            "Binder - Majestic RP",
            0x40,
        )
        sys.exit(0)


# ============================================================
# ŚCIEŻKI I KONFIGURACJA
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "binds.json"
STATS_FILE = BASE_DIR / "stats.json"
CREDS_FILE = BASE_DIR / "login.bin"
AI_KEY_FILE = BASE_DIR / "gemini_key.bin"
BG_FILE = BASE_DIR / "background.txt"
LOG_FILE = BASE_DIR / "binder.log"
CLOTHES_FILE = BASE_DIR / "clothes.json"
ICON_FILE = BASE_DIR / "binder_icon.ico"

GAME_PROCESSES = ("gta5.exe", "ragemp_v.exe", "altv.exe")
DEFAULT_PANEL = "https://admin.majestic-files.net/panel/support/38248"

START_BINDS = [
    ("r", "Rozpatruje, prosze czekać"),
    ("u", "Ukarany"),
    ("w", "Witam"),
    ("zm", "Zamykam, Miłej gry :3"),
    ("m", "Miłej gry :p"),
    ("c", "Czy to wszystko?"),
    ("a", "Aktualne?"),
    ("ttor", "/ctp 7400 3988 1124"),
]

DEFAULT_INSTANT = [
    {"k": "Numpad3", "t": ["/zzdebug"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad4", "t": ["/delveh"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad7", "t": ["/chide"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad8", "t": ["/gm"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad6", "t": ["/dl"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad9", "t": ["/esp 3"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad2", "t": ["/rid 100"], "enter": True, "seq": False, "delay": 700},
    {"k": "Numpad1", "t": ["/setdim 129480 0"], "enter": True, "seq": False, "delay": 700},
]

WIDGET_DEFS = {
    "w_today":  {"label": "Reporty + cel",     "w": 350, "h": 46, "dx": 24,  "dy": 24},
    "w_time":   {"label": "Czas pracy",        "w": 122, "h": 46, "dx": 384, "dy": 24},
    "w_ai":     {"label": "Asystent AI",       "w": 156, "h": 46, "dx": 516, "dy": 24},
    "w_left":   {"label": "Pozostało do celu", "w": 235, "h": 44, "dx": 24,  "dy": 80},
    "w_prog":   {"label": "Pasek postępu",     "w": 265, "h": 42, "dx": 268, "dy": 80},
    "w_status": {"label": "Status bindów",     "w": 142, "h": 42, "dx": 24,  "dy": 132},
    "w_total":  {"label": "Łącznie reportów",  "w": 154, "h": 42, "dx": 176, "dy": 132},
    "w_uid":    {"label": "Łapacz UID",        "w": 290, "h": 98, "dx": 24,  "dy": 190},
    "notify":   {"label": "Powiadomienie +1",  "w": 340, "h": 68, "dx": 780, "dy": 40},
}

# ============================================================
# LOGOWANIE
# ============================================================


def setup_logging():
    logger = logging.getLogger("binder")
    logger.setLevel(logging.DEBUG)
    if logger.handlers:
        return logger

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(threadName)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    return logger


log = setup_logging()

# ============================================================
# POMOCNICZE FUNKCJE (ODPORNE NA ONEDRIVE)
# ============================================================


def atomic_json_write(path: Path, data: dict):
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=1)

    for attempt in range(5):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
        except Exception as e:
            log.exception("Błąd zapisu %s: %s", path, e)
            break

    log.error("Nie udało się zapisać %s po kilku próbach (blokada pliku).", path)
    if tmp.exists():
        try:
            tmp.unlink()
        except OSError:
            pass


def safe_json_load(path: Path, default):
    if not path.exists():
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.exception("Błąd odczytu %s: %s", path, e)
        return default


# ============================================================
# SCHOWEK SYSTEMOWY (SZYBKIE WKLEJANIE POLSKICH ZNAKÓW)
# ============================================================

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]


def _get_clipboard_text():
    if not user32.OpenClipboard(None):
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _set_clipboard_text(text: str) -> bool:
    data = (text + "\0").encode("utf-16-le")
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        return False
    ptr = kernel32.GlobalLock(h)
    if not ptr:
        kernel32.GlobalFree(h)
        return False
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(h)

    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                if user32.SetClipboardData(CF_UNICODETEXT, h):
                    return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.01)

    kernel32.GlobalFree(h)
    return False


def paste_text(text: str):
    old_clip = _get_clipboard_text()
    if _set_clipboard_text(text):
        time.sleep(0.02)
        keyboard.send("ctrl+v")
        time.sleep(0.05)
        if old_clip is not None:
            _set_clipboard_text(old_clip)
    else:
        keyboard.write(text, delay=0.004)


# ============================================================
# WINDOWS DPAPI (szyfrowanie haseł i klucza API)
# ============================================================


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def dpapi(data: bytes, encrypt: bool) -> bytes:
    src = ctypes.create_string_buffer(data, len(data))
    inp = Blob(len(data), ctypes.cast(src, ctypes.c_void_p))
    out = Blob()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Błąd DPAPI")
    result = ctypes.string_at(out.data, out.size)
    ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))
    return result


def load_login():
    try:
        raw = CREDS_FILE.read_bytes()
        return json.loads(dpapi(raw, False))
    except Exception:
        return None


def save_login(email: str, password: str):
    payload = json.dumps({"email": email, "password": password}).encode()
    CREDS_FILE.write_bytes(dpapi(payload, True))


def clear_login():
    if CREDS_FILE.exists():
        CREDS_FILE.unlink(missing_ok=True)


def load_ai_key() -> str:
    try:
        raw = AI_KEY_FILE.read_bytes()
        return dpapi(raw, False).decode("utf-8").strip()
    except Exception:
        return ""


def save_ai_key(key: str):
    k = (key or "").strip()
    if not k:
        clear_ai_key()
        return
    AI_KEY_FILE.write_bytes(dpapi(k.encode("utf-8"), True))


def clear_ai_key():
    if AI_KEY_FILE.exists():
        AI_KEY_FILE.unlink(missing_ok=True)


# ============================================================
# STAN APLIKACJI
# ============================================================

lock = threading.RLock()
busy_lock = threading.Lock()


def default_widgets():
    out = {}
    for k, d in WIDGET_DEFS.items():
        out[k] = {
            "on": k in ("w_today", "w_time", "w_ai", "w_uid", "notify"),
            "x": d["dx"],
            "y": d["dy"],
            "scale": 100,
        }
    return out


def default_state():
    return {
        "on": True,
        "gameOnly": True,
        "binds": [{"p": ".", "c": c, "t": [t], "seq": False, "delay": 700} for c, t in START_BINDS],
        "instant": [b.copy() for b in DEFAULT_INSTANT],
        "kb": [],
        "ai": {
            "model": "gemini-3.8-flash",
            "prompt": (
                "Jesteś szybkim asystentem administratora na serwerze Majestic RP (GTA V). "
                "Odpowiadaj zwięźle po polsku na podstawie przekazanej Bazy Wiedzy / regulaminu. "
                "Zawsze podawaj konkretny punkt regulaminu, wymiar kary oraz gotową komendę do wpisania na czacie "
                "(np. /ajail [UID] [czas] [powód] lub /ban [UID] [dni] [powód]), jeśli dotyczy kary."
            ),
        },
        "panel": DEFAULT_PANEL,
        "panelMode": "inside",
        "goal": 30,
        "hud": True,
        "hudcfg": {
            "opacity": 235,
            "acc": "#ff2d6a",
            "bg": "#140b10",
            "radius": 100,
            "notify": True,
            "ntime": 3,
            "ntext": "Dostałeś report!",
            "nsound": False,
            "nacc": "#ff2d6a",
            "nbg": "#140b10",
            "sync": True,
            "widgets": default_widgets(),
        },
        "counters": [
            {"id": "rep", "name": "Reporty", "binds": [".zm", ".bo", ".off"]}
        ],
        "theme": {
            "acc": "#ff2d6a",
            "bg": "#07060c",
            "panel": "#14121c",
            "dim": 40,
            "op": 75,
        },
    }


state = safe_json_load(DATA_FILE, default_state())
if not isinstance(state, dict):
    state = default_state()

_defaults = default_state()
for k, v in _defaults.items():
    state.setdefault(k, v)
state["hudcfg"] = {**_defaults["hudcfg"], **state.get("hudcfg", {})}
state["theme"] = {**_defaults["theme"], **state.get("theme", {})}
state["ai"] = {**_defaults["ai"], **state.get("ai", {})}
if str(state["ai"].get("model", "")).startswith("gemini-2."):
    state["ai"]["model"] = "gemini-3.8-flash"

_w_def = default_widgets()
_w_cur = state["hudcfg"].get("widgets")
if not isinstance(_w_cur, dict):
    _w_cur = {}
for wk, wv in _w_def.items():
    if wk not in _w_cur or not isinstance(_w_cur[wk], dict):
        _w_cur[wk] = wv.copy()
    else:
        for fk, fv in wv.items():
            _w_cur[wk].setdefault(fk, fv)
state["hudcfg"]["widgets"] = _w_cur

for b in state.get("binds", []):
    if isinstance(b.get("t"), str):
        b["t"] = [b["t"]]
    b.setdefault("seq", False)
    b.setdefault("delay", 700)

for b in state.get("instant", []):
    b["k"] = b["k"].replace("num ", "Numpad")
    if b["k"].startswith("f"):
        b["k"] = b["k"].upper()
    if isinstance(b.get("t"), str):
        b["t"] = [b["t"]]
    b.setdefault("seq", False)
    b.setdefault("delay", 700)

ST = {"log": {}, "use": {}, "time": {}}
_loaded_stats = safe_json_load(STATS_FILE, {})
if isinstance(_loaded_stats, dict):
    ST.update(_loaded_stats)
for _k in ("log", "use", "time"):
    if not isinstance(ST.get(_k), dict):
        ST[_k] = {}

# ============================================================
# ZMIENNE RUNTIME
# ============================================================

panel_window = None
ai_popup_window = None
last_game_hwnd = None
view = [False, 0]
capturing = False
busy = False
buf = ""
buf_last_time = 0.0
chat_open = False

edit_mode = False
notify_info = {"seq": 0, "name": "", "today": 0, "goal": 0, "ts": 0.0}
BUF_TIMEOUT = 2.0


def set_busy(val: bool):
    global busy
    with busy_lock:
        busy = val


def is_busy() -> bool:
    with busy_lock:
        return busy


# ============================================================
# ASYSTENT AI (GEMINI + BAZA WIEDZY)
# ============================================================


def build_knowledge_context() -> str:
    with lock:
        kb_items = list(state.get("kb", []))
        base_prompt = state.get("ai", {}).get("prompt", _defaults["ai"]["prompt"])

    sections = [base_prompt]
    if kb_items:
        sections.append("\n=== BAZA WIEDZY / ZASADY SERWERA ===")
        for item in kb_items:
            title = (item.get("title") or "Notatka").strip()
            text = (item.get("text") or "").strip()
            if text:
                sections.append(f"\n--- {title} ---\n{text}")
    else:
        sections.append("\n(Brak dodatkowych notatek w Bazie Wiedzy – oprzyj się na ogólnej wiedzy o serwerach Majestic RP / GTA V RP i zaznacz, jeśli brakuje konkretnego taryfikatora).")

    return "\n".join(sections)


def ask_gemini(question: str, include_uid: bool = True) -> dict:
    if not HAS_GENAI:
        return {
            "ok": False,
            "error": "Brak biblioteki google-genai. Wpisz w terminalu: py -m pip install google-genai",
        }

    api_key = load_ai_key()
    if not api_key:
        return {
            "ok": False,
            "error": "Brak klucza API Gemini. Ustaw go w zakładce Ustawienia -> Asystent AI.",
        }

    q = (question or "").strip()
    if not q:
        return {"ok": False, "error": "Wpisz pytanie."}

    uid_ctx = ""
    if include_uid:
        uinfo = uid_catcher.info()
        scanned_at = uinfo.get("scanned", 0)
        if scanned_at and (time.time() - scanned_at) <= 60.0 and uinfo.get("uid"):
            uid_ctx = f"\n[Kontekst z Łapacza UID: aktualnie namierzony gracz ma UID {uinfo.get('uid')} (nick: {uinfo.get('nick') or 'nieznany'}). Jeśli odpowiedź zawiera komendę kary, podstaw to UID.]"

    with lock:
        model_name = state.get("ai", {}).get("model", "gemini-3.8-flash") or "gemini-3.8-flash"
    if model_name.startswith("gemini-2."):  # stare modele nie działają dla nowych kont
        model_name = "gemini-3.8-flash"

    sys_inst = build_knowledge_context()

    try:
        client = genai.Client(api_key=api_key)
        cfg = types.GenerateContentConfig(system_instruction=sys_inst, temperature=0.2)
        # przy przeciążeniu (503) ponawiamy, a potem próbujemy lżejszego modelu
        attempts = [model_name, model_name, "gemini-3.5-flash-lite"]
        for i, name in enumerate(attempts):
            try:
                resp = client.models.generate_content(model=name, contents=q + uid_ctx, config=cfg)
                break
            except Exception as e:
                if "503" not in str(e) or i == len(attempts) - 1:
                    raise
                log.warning("Gemini przeciążony (%s), ponawiam", name)
                time.sleep(1.5)
        answer = (resp.text or "").strip()
        if not answer:
            return {"ok": False, "error": "Model zwrócił pustą odpowiedź."}

        # Wyciąganie potencjalnych komend (linie zaczynające się od / lub tekst w backtickach `/...`)
        cmds = []
        for m in re.finditer(r"`(/[a-zA-Z0-9_]+[^`\n]*)`", answer):
            c = m.group(1).strip()
            if c not in cmds:
                cmds.append(c)
        for line in answer.splitlines():
            clean = line.strip().lstrip("-*•> ").strip("`")
            if clean.startswith("/") and len(clean) > 2 and clean not in cmds:
                cmds.append(clean)

        return {"ok": True, "text": answer, "commands": cmds[:4]}
    except Exception as e:
        log.exception("ask_gemini error")
        return {"ok": False, "error": f"Błąd API Gemini: {e}"}


# ============================================================
# STATYSTYKI
# ============================================================


def keep_stats():
    with lock:
        atomic_json_write(STATS_FILE, ST)


def push_notify(c=None):
    with lock:
        counters = state.get("counters") or []
        if c is None:
            c = next((x for x in counters if x.get("id") == "rep"), counters[0] if counters else {"id": "rep", "name": "Reporty"})
        today = time.strftime("%Y-%m-%d")
        n = sum(
            1 for t in ST["log"].get(c.get("id", ""), [])
            if time.strftime("%Y-%m-%d", time.localtime(t)) == today
        )
        main_id = (next((x for x in counters if x.get("id") == "rep"), counters[0]) if counters else {}).get("id")
        is_main = bool(main_id) and c.get("id") == main_id
        notify_info.update(
            seq=notify_info["seq"] + 1,
            name=c.get("name", "Report"),
            today=n,
            goal=max(1, int(state.get("goal", 30))) if is_main else 0,
            ts=time.time(),
        )
    if state["hudcfg"].get("nsound"):
        threading.Thread(
            target=lambda: winsound.MessageBeep(winsound.MB_ICONASTERISK),
            daemon=True,
        ).start()


def record(trig: str):
    with lock:
        ST["use"][trig] = ST["use"].get(trig, 0) + 1
        hit = None
        for c in state["counters"]:
            if trig.lower() in [x.lower() for x in c.get("binds", [])]:
                ST["log"].setdefault(c["id"], []).append(time.time())
                if hit is None:
                    hit = c
        keep_stats()
        if hit is not None:
            push_notify(hit)


def clock_loop():
    ticks = 0
    while True:
        time.sleep(1)
        try:
            with lock:
                d = time.strftime("%Y-%m-%d")
                ST["time"][d] = ST["time"].get(d, 0) + 1
                ticks += 1
                if ticks >= 30:
                    ticks = 0
                    keep_stats()
        except Exception:
            log.exception("clock_loop")


# ============================================================
# DETEKCJA GRY
# ============================================================


def in_game() -> bool:
    global last_game_hwnd
    try:
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        fg = u.GetForegroundWindow()
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)
        if not h:
            return False
        name = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
        k.CloseHandle(h)
        low = name.value.lower()
        matched = any(low.endswith(proc) for proc in GAME_PROCESSES)
        if matched:
            last_game_hwnd = fg
        return matched
    except Exception:
        log.exception("in_game")
        return False


def own_window() -> bool:
    try:
        u = ctypes.windll.user32
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == os.getpid()
    except Exception:
        return False


def focus_game_and_paste(cmd: str, send_enter: bool = False):
    """Przełącza fokus na okno gry (jeśli jest otwarte), otwiera czat i wkleja komendę."""
    def _worker():
        try:
            if last_game_hwnd and user32.IsWindow(last_game_hwnd):
                user32.ShowWindow(last_game_hwnd, 9)
                user32.SetForegroundWindow(last_game_hwnd)
                time.sleep(0.18)
                keyboard.send("t")
                time.sleep(0.16)
                paste_text(cmd)
                if send_enter:
                    time.sleep(0.05)
                    keyboard.send("enter")
            else:
                _set_clipboard_text(cmd)
        except Exception:
            log.exception("focus_game_and_paste")

    threading.Thread(target=_worker, daemon=True).start()


# ============================================================
# SZYBKIE OKIENKO ASYSTENTA AI NAD GRĄ (POPUP Z NAKŁADKI HUD)
# ============================================================

AI_POPUP_HTML = r"""<!doctype html><meta charset="utf-8">
<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');
:root{--acc:#ff2d6a;--bg:#140b10;--text:#f4f1fa;--mute:#9b94ad;--good:#43d9a3;--bad:#ff6b5e;}
*{box-sizing:border-box;font-family:Poppins,'Segoe UI',sans-serif}
html,body{margin:0;height:100%;background:transparent;overflow:hidden;color:var(--text)}
.box{
  height:100%;display:flex;flex-direction:column;
  background:linear-gradient(165deg, color-mix(in srgb, var(--acc) 14%, var(--bg)), var(--bg));
  border:1.5px solid var(--acc);border-radius:18px;
  box-shadow:0 16px 48px rgba(0,0,0,.75), 0 0 24px color-mix(in srgb, var(--acc) 28%, transparent);
  padding:12px 14px;
}
.top{display:flex;align-items:center;gap:8px;margin-bottom:8px;cursor:move;user-select:none}
.dot{width:9px;height:9px;border-radius:50%;background:var(--acc);box-shadow:0 0 10px var(--acc)}
.top b{font-size:13px;letter-spacing:.4px;flex:1}
.xbtn{
  background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.15);color:var(--text);
  border-radius:999px;width:24px;height:24px;cursor:pointer;font-size:12px;display:grid;place-items:center;
}
.xbtn:hover{background:var(--acc);border-color:var(--acc)}
.uid-bar{
  display:none;align-items:center;justify-content:space-between;gap:8px;
  background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.1);
  border-radius:10px;padding:5px 10px;margin-bottom:8px;font-size:11.5px;
}
.uid-bar.show{display:flex}
.uid-bar b{color:var(--acc)}
.inp-row{display:flex;gap:6px;margin-bottom:8px}
input{
  flex:1;background:rgba(0,0,0,.45);border:1px solid rgba(255,255,255,.15);color:var(--text);
  border-radius:12px;padding:8px 12px;font-size:13px;outline:none;
}
input:focus{border-color:var(--acc)}
.ask{
  background:var(--acc);border:0;color:#fff;font-weight:700;
  border-radius:12px;padding:0 14px;cursor:pointer;font-size:12.5px;
}
.ask:disabled{opacity:.5;cursor:wait}
.ans{
  flex:1;overflow-y:auto;background:rgba(0,0,0,.32);border:1px solid rgba(255,255,255,.08);
  border-radius:12px;padding:10px 12px;font-size:12.5px;line-height:1.45;white-space:pre-wrap;
}
.ans.empty{color:var(--mute);display:grid;place-items:center;text-align:center}
.cmds{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.cmd-chip{
  display:flex;align-items:center;gap:6px;background:color-mix(in srgb, var(--acc) 22%, #000);
  border:1px solid var(--acc);border-radius:999px;padding:4px 10px;font-size:11.5px;
}
.cmd-chip code{font-family:Consolas,monospace;color:#fff;font-weight:600}
.cmd-chip button{
  background:var(--acc);border:0;color:#fff;border-radius:999px;
  padding:2px 8px;font-size:10.5px;font-weight:700;cursor:pointer;
}
::-webkit-scrollbar{width:5px}::-webkit-scrollbar-thumb{background:rgba(255,255,255,.2);border-radius:10px}
</style>
<div class="box">
  <div class="top pywebview-drag-region">
    <span class="dot"></span>
    <b>Asystent AI · Szybkie pytanie</b>
    <button class="xbtn" onclick="pywebview.api.close_ai_popup()">✕</button>
  </div>
  <div class="uid-bar" id="uid-bar">
    <span>Namierzony gracz: <b id="uid-val"></b></span>
    <button class="ask" style="padding:3px 9px;font-size:11px" onclick="insertUid()">+ Wstaw UID</button>
  </div>
  <div class="inp-row">
    <input id="q" placeholder="Np. wylogował się podczas kajdanek, ile jaila?" onkeydown="if(event.key==='Enter')sendQ();if(event.key==='Escape')pywebview.api.close_ai_popup()">
    <button class="ask" id="btn" onclick="sendQ()">Zapytaj</button>
  </div>
  <div class="ans empty" id="ans">Zadaj pytanie o regulamin lub karę.<br>AI korzysta z Twojej Bazy Wiedzy.</div>
  <div class="cmds" id="cmds"></div>
</div>
<script>
let curUid = '';
function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function insertUid(){
  if(!curUid) return;
  const inp = document.getElementById('q');
  inp.value = (inp.value + ' (UID: ' + curUid + ')').trim();
  inp.focus();
}
async function sendQ(){
  const inp = document.getElementById('q');
  const btn = document.getElementById('btn');
  const ans = document.getElementById('ans');
  const cmds = document.getElementById('cmds');
  const text = inp.value.trim();
  if(!text || btn.disabled) return;
  btn.disabled = true;
  btn.textContent = '…';
  ans.classList.remove('empty');
  ans.textContent = 'Analizuję Bazę Wiedzy…';
  cmds.innerHTML = '';
  try{
    const res = await pywebview.api.ai_ask(text);
    if(!res.ok){
      ans.innerHTML = '<span style="color:var(--bad)">' + esc(res.error) + '</span>';
    } else {
      ans.textContent = res.text;
      if(res.commands && res.commands.length){
        cmds.innerHTML = res.commands.map(c => `
          <div class="cmd-chip">
            <code>${esc(c)}</code>
            <button onclick="copyCmd(this, ${JSON.stringify(c)})">Kopiuj</button>
            <button style="background:var(--good);color:#04231a" onclick="pasteCmd(${JSON.stringify(c)})">Wklej do gry</button>
          </div>
        `).join('');
      }
    }
  } finally {
    btn.disabled = false;
    btn.textContent = 'Zapytaj';
  }
}
async function copyCmd(btn, cmd){
  await pywebview.api.uid_copy(cmd);
  const old = btn.textContent;
  btn.textContent = '✓';
  setTimeout(() => btn.textContent = old, 1000);
}
async function pasteCmd(cmd){
  await pywebview.api.ai_paste_game(cmd);
}
addEventListener('pywebviewready', async () => {
  const cfg = await pywebview.api.ai_popup_init();
  if(cfg.acc) document.documentElement.style.setProperty('--acc', cfg.acc);
  if(cfg.bg) document.documentElement.style.setProperty('--bg', cfg.bg);
  if(cfg.uid){
    curUid = cfg.uid;
    document.getElementById('uid-val').textContent = cfg.uid + (cfg.nick ? ' (' + cfg.nick + ')' : '');
    document.getElementById('uid-bar').classList.add('show');
  }
  setTimeout(() => document.getElementById('q').focus(), 80);
});
</script>
"""


def open_ai_popup():
    global ai_popup_window
    if ai_popup_window:
        try:
            ai_popup_window.restore()
            ai_popup_window.show()
            return
        except Exception:
            ai_popup_window = None

    with lock:
        wc = state["hudcfg"]["widgets"].get("w_ai", {"x": 516, "y": 24})
        px = int(wc.get("x", 516))
        py = int(wc.get("y", 24)) + 54

    sw = max(800, user32.GetSystemMetrics(78))
    sh = max(600, user32.GetSystemMetrics(79))
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)

    w, h = 440, 310
    px = max(vx + 10, min(vx + sw - w - 10, px))
    py = max(vy + 10, min(vy + sh - h - 10, py))

    def _create():
        global ai_popup_window
        try:
            win = webview.create_window(
                "Asystent AI",
                html=AI_POPUP_HTML,
                js_api=Api(),
                width=w,
                height=h,
                x=px,
                y=py,
                frameless=True,
                on_top=True,
                transparent=True,
                easy_drag=True,
            )

            def _on_closed():
                global ai_popup_window
                ai_popup_window = None

            win.events.closed += _on_closed
            ai_popup_window = win
        except Exception:
            log.exception("open_ai_popup")

    threading.Thread(target=_create, daemon=True).start()


def close_ai_popup():
    global ai_popup_window
    if ai_popup_window:
        try:
            ai_popup_window.destroy()
        except Exception:
            pass
        ai_popup_window = None


# ============================================================
# NATYWNY SILNIK NAKŁADKI GDI+ (WIN32 PER-PIXEL ALPHA OVERLAY)
# ============================================================

gdi32 = ctypes.windll.gdi32
gdiplus = ctypes.windll.gdiplus

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", wintypes.UINT),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", ctypes.c_void_p),
    ]


class RectF(ctypes.Structure):
    _fields_ = [
        ("X", ctypes.c_float),
        ("Y", ctypes.c_float),
        ("Width", ctypes.c_float),
        ("Height", ctypes.c_float),
    ]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

gdiplus.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p]
gdiplus.GdipCreateFromHDC.argtypes = [wintypes.HDC, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetTextRenderingHint.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipGraphicsClear.argtypes = [ctypes.c_void_p, wintypes.DWORD]
gdiplus.GdipCreateSolidFill.argtypes = [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeleteBrush.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreatePen1.argtypes = [wintypes.DWORD, ctypes.c_float, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeletePen.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreatePath.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeletePath.argtypes = [ctypes.c_void_p]
gdiplus.GdipAddPathArc.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
gdiplus.GdipAddPathRectangle.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
gdiplus.GdipClosePathFigure.argtypes = [ctypes.c_void_p]
gdiplus.GdipFillPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
gdiplus.GdipDrawPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
gdiplus.GdipFillEllipse.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
gdiplus.GdipSetClipPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipResetClip.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreateFontFamilyFromName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeleteFontFamily.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreateFont.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeleteFont.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreateStringFormat.argtypes = [ctypes.c_int, wintypes.LANGID, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipDeleteStringFormat.argtypes = [ctypes.c_void_p]
gdiplus.GdipSetStringFormatAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetStringFormatLineAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetStringFormatFlags.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipDrawString.argtypes = [
    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p,
    ctypes.POINTER(RectF), ctypes.c_void_p, ctypes.c_void_p,
]


def _argb(hex_color: str, alpha: int = 255) -> int:
    s = (hex_color or "#140b10").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        s = "140b10"
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
    except ValueError:
        r, g, b = 20, 11, 16
    a = max(0, min(255, int(alpha)))
    return ((a & 0xFF) << 24) | ((r & 0xFF) << 16) | ((g & 0xFF) << 8) | (b & 0xFF)


def _tint(hex_color: str, f: float = 0.5) -> str:
    """Jaśniejszy odcień koloru (domieszka bieli)."""
    v = _argb(hex_color)
    return "#" + "".join(f"{int(c + (255 - c) * f):02x}" for c in ((v >> 16) & 255, (v >> 8) & 255, v & 255))


def _round_rect_path(x: float, y: float, w: float, h: float, r: float):
    path = ctypes.c_void_p()
    gdiplus.GdipCreatePath(0, ctypes.byref(path))
    r = max(0.0, min(r, w / 2.0 - 0.5, h / 2.0 - 0.5))
    if r < 1.0:
        gdiplus.GdipAddPathRectangle(path, x, y, w, h)
    else:
        d = r * 2.0
        gdiplus.GdipAddPathArc(path, x, y, d, d, 180.0, 90.0)
        gdiplus.GdipAddPathArc(path, x + w - d, y, d, d, 270.0, 90.0)
        gdiplus.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0.0, 90.0)
        gdiplus.GdipAddPathArc(path, x, y + h - d, d, d, 90.0, 90.0)
        gdiplus.GdipClosePathFigure(path)
    return path


def _draw_text(g, text: str, font, brush, x: float, y: float, w: float, h: float, align: int = 1, valign: int = 1):
    fmt = ctypes.c_void_p()
    gdiplus.GdipCreateStringFormat(0, 0, ctypes.byref(fmt))
    gdiplus.GdipSetStringFormatAlign(fmt, align)
    gdiplus.GdipSetStringFormatLineAlign(fmt, valign)
    gdiplus.GdipSetStringFormatFlags(fmt, 0x00001000)
    rect = RectF(float(x), float(y), float(w), float(h))
    gdiplus.GdipDrawString(g, text, -1, font, ctypes.byref(rect), fmt, brush)
    gdiplus.GdipDeleteStringFormat(fmt)


def _words_left(n: int) -> str:
    if n == 1:
        return "został jeszcze 1 report"
    few = (n % 10 >= 2) and (n % 10 <= 4) and (n % 100 < 12 or n % 100 > 14)
    return f"zostały jeszcze {n} reporty" if few else f"zostało jeszcze {n} reportów"


def _fill(g, x, y, w, h, r, color):
    path = _round_rect_path(x, y, w, h, r)
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(color, ctypes.byref(brush))
    gdiplus.GdipFillPath(g, brush, path)
    gdiplus.GdipDeleteBrush(brush)
    gdiplus.GdipDeletePath(path)


def _text(g, fam, text, size, color, x, y, w, h, bold=1, align=0):
    font, brush = ctypes.c_void_p(), ctypes.c_void_p()
    gdiplus.GdipCreateFont(fam, size, bold, 2, ctypes.byref(font))
    gdiplus.GdipCreateSolidFill(color, ctypes.byref(brush))
    _draw_text(g, text, font, brush, x, y, w, h, align=align, valign=1)
    gdiplus.GdipDeleteBrush(brush)
    gdiplus.GdipDeleteFont(font)


def _draw_uid(g, fam, info, x, y, w, h, s, acc, op, hover):
    """Karta Łapacza UID z animacjami; hover to 'uid', 'nick' albo None."""
    now = time.time()
    a = lambda color, f=1.0: _argb(color, int(op * f))

    scanned_at = info.get("scanned", 0)
    age = now - scanned_at
    expired = (scanned_at > 0 and age > 30.0)

    warn = info.get("unsure") and not expired
    tone = "#ffb224" if warn else acc

    if age < 1.6:
        pen = ctypes.c_void_p()
        fade = (1 - age / 1.6) * (0.6 + 0.4 * abs(((age * 3) % 2) - 1))
        gdiplus.GdipCreatePen1(a(tone, fade), 6 * s, 2, ctypes.byref(pen))
        path = _round_rect_path(x + s, y + s, w - 2 * s, h - 2 * s, 20 * s)
        gdiplus.GdipDrawPath(g, pen, path)
        gdiplus.GdipDeletePath(path)
        gdiplus.GdipDeletePen(pen)

    pulse = abs(((now * 0.9) % 2) - 1)
    for d, f in ((13 + 5 * pulse, 0.25), (7, 1.0)):
        _fill(g, x + (19 - d / 2) * s, y + (16 - d / 2) * s, d * s, d * s, d * s / 2, a(tone, f))
    title = "SKANUJĘ…" if info.get("busy") else ("SPRAWDŹ W GRZE" if warn else "ŁAPACZ UID")
    _text(g, fam, title, 11 * s, a(tone), x + 30 * s, y + 7 * s, 160 * s, 18 * s)
    scan_time = "" if expired else info.get("time", "")
    _text(g, fam, scan_time, 11 * s, a("#a59fb8"), x + w - 90 * s, y + 7 * s, 76 * s, 18 * s, 0, 2)
    if info.get("busy"):
        pos = (now * 1.4) % 1
        _fill(g, x + (12 + pos * 200) * s, y + 27 * s, 60 * s, 2.5 * s, s, a(acc))

    copied_key, copied_at = info.get("copied") or ("", 0)
    for i, (key, label, top, hh, size) in enumerate((("uid", "UID", 32, 33, 20), ("nick", "NICK", 69, 24, 14))):
        t = max(0.0, min(1.0, (age - i * 0.12) / 0.45))
        dx = (1 - t) ** 3 * 46 * s
        alpha = 0.2 + 0.8 * t
        rx, ry, rw, rh = x + 10 * s + dx, y + top * s, w - 20 * s - dx, hh * s
        since = now - copied_at
        done = copied_key == key and since < 1.4
        raw_val = None if expired else info.get(key)
        _fill(g, rx, ry, rw, rh, 10 * s, a("#ffffff", (0.17 if hover == key and raw_val else 0.07) * alpha))
        if done:
            _fill(g, rx, ry, rw * min(1.0, since / 0.3), rh, 10 * s, a("#2fbf87", 0.75 * min(1.0, (1.4 - since) / 0.5)))
        if hover == key and raw_val:
            _fill(g, rx + 3 * s, ry + 6 * s, 3 * s, rh - 12 * s, 1.5 * s, a(acc))
        _text(g, fam, label, 10 * s, a(acc, alpha), rx + 12 * s, ry, 34 * s, rh)
        value = raw_val or ("—" if key == "uid" else "brak skanu")
        _text(g, fam, value, size * s, a("#ffffff", alpha), rx + 48 * s, ry, rw - 56 * s, rh)
        note = "✓ skopiowano" if done else ("kliknij, by kopiować" if hover == key and raw_val else "")
        if note:
            _text(g, fam, note, 10 * s, a("#ffffff"), rx, ry, rw - 10 * s, rh, 0, 2)


gdiplus.GdipCreatePen2.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipCreateLineBrushFromRect.argtypes = [ctypes.POINTER(RectF), wintypes.DWORD, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]


def _shine(g, path, x, y, w, h, s, acc, op, now, index):
    """Płynąca gradientowa ramka i przelatujący błysk."""
    span = max(40.0, w * 0.6)
    rect = RectF(x + (now * 90 * s) % (span * 2), y, span, h)
    for width, strength in ((7.0, 0.16), (4.0, 0.3), (1.8, 1.0)):
        brush, pen = ctypes.c_void_p(), ctypes.c_void_p()
        gdiplus.GdipCreateLineBrushFromRect(ctypes.byref(rect), _argb(acc, int(op * strength)),
                                            _argb(_tint(acc, 0.85), int(op * strength)), 0, 3, ctypes.byref(brush))
        gdiplus.GdipCreatePen2(brush, width * s, 2, ctypes.byref(pen))
        gdiplus.GdipDrawPath(g, pen, path)
        gdiplus.GdipDeletePen(pen)
        gdiplus.GdipDeleteBrush(brush)

    pos = ((now + index * 0.35) % 4.0) / 0.9
    if pos < 1:
        gdiplus.GdipSetClipPath(g, path, 0)
        sx = x - 40 * s + (w + 80 * s) * pos
        for i in range(-4, 5):
            _fill(g, sx + i * 4 * s, y, 4 * s, h, 0, _argb("#ffffff", int(op * 0.13 * (1 - abs(i) / 5))))
        gdiplus.GdipResetClip(g)


class NativeHudEngine:
    """Pojedyncze, natywne okno GDI+ z obsługą przeciągania i klikania widżetów na żywo."""

    def __init__(self):
        self.hwnd = None
        self._wndproc_ref = None
        self._drag_wkey = None
        self._drag_start_pt = (0, 0)
        self._drag_orig_xy = (0, 0)
        self._widget_rects = {}
        self._visible = False
        self._last_render_sig = None
        self._shown_at = 0.0
        self._count, self._bump_at, self._prog = None, 0.0, 0.0

    def _hit_test(self, sx: int, sy: int):
        for wkey in reversed(list(WIDGET_DEFS.keys())):
            rc = self._widget_rects.get(wkey)
            if rc:
                rx, ry, rw, rh = rc
                if rx <= sx <= rx + rw and ry <= sy <= ry + rh:
                    return wkey
        return None

    def _uid_zone(self, sx, sy):
        rc = self._widget_rects.get("w_uid")
        if not rc:
            return None
        info = uid_catcher.info()
        if not info.get("scanned") or (time.time() - info.get("scanned", 0)) > 30.0:
            return None
        rx, ry, rw, rh = rc
        k = rh / 98.0
        if not rx + 10 * k <= sx <= rx + rw - 10 * k:
            return None
        row = (sy - ry) / k
        return "uid" if 32 <= row <= 65 else ("nick" if 69 <= row <= 93 else None)

    def _ai_hover(self, sx: int, sy: int) -> bool:
        rc = self._widget_rects.get("w_ai")
        if not rc:
            return False
        rx, ry, rw, rh = rc
        return rx <= sx <= rx + rw and ry <= sy <= ry + rh

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        WM_LBUTTONDOWN = 0x0201
        WM_MOUSEMOVE = 0x0200
        WM_LBUTTONUP = 0x0202
        WM_CAPTURECHANGED = 0x0215

        if msg == WM_LBUTTONDOWN and not edit_mode:
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            if self._ai_hover(pt.x, pt.y):
                open_ai_popup()
                return 0
            key = self._uid_zone(pt.x, pt.y)
            if key:
                uid_catcher.copy(key)
                return 0

        if msg == WM_LBUTTONDOWN and edit_mode:
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            hit = self._hit_test(pt.x, pt.y)
            if hit:
                self._drag_wkey = hit
                self._drag_start_pt = (pt.x, pt.y)
                with lock:
                    wc = state["hudcfg"]["widgets"].get(hit, {})
                    self._drag_orig_xy = (int(wc.get("x", 0)), int(wc.get("y", 0)))
                user32.SetCapture(hwnd)
                return 0

        elif msg == WM_MOUSEMOVE and self._drag_wkey:
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            dx = pt.x - self._drag_start_pt[0]
            dy = pt.y - self._drag_start_pt[1]
            with lock:
                w = state["hudcfg"]["widgets"].get(self._drag_wkey)
                if w:
                    w["x"] = self._drag_orig_xy[0] + dx
                    w["y"] = self._drag_orig_xy[1] + dy
            self._last_render_sig = None
            return 0

        elif msg in (WM_LBUTTONUP, WM_CAPTURECHANGED) and self._drag_wkey:
            self._drag_wkey = None
            user32.ReleaseCapture()
            with lock:
                atomic_json_write(DATA_FILE, state)
            self._last_render_sig = None
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def create_window(self):
        token = ctypes.c_void_p()
        si = GdiplusStartupInput(1, None, False, False)
        gdiplus.GdiplusStartup(ctypes.byref(token), ctypes.byref(si), None)

        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "MajesticNativeHudOverlay_v3"
        self._wndproc_ref = WNDPROC(self._wnd_proc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, 32646)
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        WS_POPUP = 0x80000000
        WS_EX_LAYERED = 0x00080000
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TRANSPARENT = 0x00000020

        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = max(800, user32.GetSystemMetrics(78))
        vh = max(600, user32.GetSystemMetrics(79))

        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.hwnd = user32.CreateWindowExW(
            ex_style,
            cls_name,
            "MajesticHUD",
            WS_POPUP,
            vx,
            vy,
            vw,
            vh,
            None,
            None,
            hinst,
            None,
        )

    def render_frame(self):
        if not self.hwnd:
            return

        with lock:
            c = state["hudcfg"]
            widgets = {k: v.copy() for k, v in c.get("widgets", {}).items()}
            hud_on = bool(state.get("hud", True))
            binds_on = bool(state.get("on", True))
            goal = max(1, int(state.get("goal", 30)))
            game_only = bool(state.get("gameOnly", True))
            opacity = max(40, min(255, int(c.get("opacity", 235))))
            radius_pct = max(0, min(100, int(c.get("radius", 100))))
            acc_hex = c.get("acc", "#ff2d6a")
            bg_hex = c.get("bg", "#140b10")
            n_enabled = bool(c.get("notify", True))
            n_dur = max(1.0, float(c.get("ntime", 3)))
            n_text = str(c.get("ntext", "Dostałeś report!") or "Dostałeś report!")
            n_acc = c.get("nacc", "#ff2d6a")
            n_bg = c.get("nbg", "#140b10")

            counters = state.get("counters") or []
            counter = next((x for x in counters if x.get("id") == "rep"), counters[0] if counters else {"id": "rep", "name": "Reporty"})
            log_list = ST["log"].get(counter.get("id", ""), [])
            today_str = time.strftime("%Y-%m-%d")
            today_cnt = sum(1 for t in log_list if time.strftime("%Y-%m-%d", time.localtime(t)) == today_str)
            total_cnt = len(log_list)
            sec_today = int(ST["time"].get(today_str, 0))

        now_t = time.time()
        game_ok = (not game_only) or in_game()
        is_edit = bool(edit_mode)

        active_widgets = []
        for wkey, wdef in WIDGET_DEFS.items():
            wc = widgets.get(wkey, {"on": True, "x": wdef["dx"], "y": wdef["dy"], "scale": 100})
            if not wc.get("on", True):
                continue
            if wkey == "notify":
                age = now_t - notify_info["ts"] if notify_info["seq"] else 999.0
                if is_edit or (n_enabled and notify_info["seq"] > 0 and age < n_dur and game_ok):
                    active_widgets.append((wkey, wdef, wc))
            else:
                if is_edit or (hud_on and game_ok):
                    active_widgets.append((wkey, wdef, wc))

        if not active_widgets:
            if self._visible:
                user32.ShowWindow(self.hwnd, 0)
                self._visible = False
                self._widget_rects.clear()
                self._last_render_sig = None
            return

        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x00000020
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        cursor = POINT()
        user32.GetCursorPos(ctypes.byref(cursor))
        hover = None if is_edit else self._uid_zone(cursor.x, cursor.y)
        ai_hov = False if is_edit else self._ai_hover(cursor.x, cursor.y)
        want_ex = (ex & ~WS_EX_TRANSPARENT) if (is_edit or hover or ai_hov) else (ex | WS_EX_TRANSPARENT)
        if want_ex != ex:
            user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, want_ex)

        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = max(800, user32.GetSystemMetrics(78))
        vh = max(600, user32.GetSystemMetrics(79))

        rects = {}
        min_x, min_y = vx + vw, vy + vh
        max_x, max_y = vx, vy

        for wkey, wdef, wc in active_widgets:
            scl = max(50, min(220, int(wc.get("scale", 100)))) / 100.0
            w = max(32, int(round(wdef["w"] * scl)))
            h = max(24, int(round(wdef["h"] * scl)))
            px = max(vx, min(vx + vw - w, int(wc.get("x", wdef["dx"]))))
            py = max(vy, min(vy + vh - h, int(wc.get("y", wdef["dy"]))))
            rects[wkey] = (px, py, w, h, scl)
            min_x = min(min_x, px - 4)
            min_y = min(min_y, py - 4)
            max_x = max(max_x, px + w + 4)
            max_y = max(max_y, py + h + 4)

        self._widget_rects = {k: (v[0], v[1], v[2], v[3]) for k, v in rects.items()}

        box_w = max(16, max_x - min_x)
        box_h = max(16, max_y - min_y)

        n_age_step = int((now_t - notify_info["ts"]) * 20) if notify_info["seq"] else -1
        uid_info = uid_catcher.info()
        uid_expired = bool(uid_info.get("scanned", 0) > 0 and (now_t - uid_info.get("scanned", 0)) > 30.0)
        if not self._visible:
            self._shown_at = now_t
        if self._count is not None and today_cnt != self._count:
            self._bump_at = now_t
        self._count = today_cnt
        target = min(1.0, today_cnt / float(goal))
        self._prog += (target - self._prog) * 0.12
        moving = now_t - self._shown_at < 0.9 or now_t - self._bump_at < 1.2 or abs(target - self._prog) > 0.004
        sig = (
            int(now_t * (30 if moving else 10)),
            tuple(sorted(uid_info.items())), uid_expired, hover, ai_hov,
            int(now_t * (30 if uid_info.get("busy") or now_t - max(uid_info.get("scanned", 0), (uid_info.get("copied") or ("", 0))[1]) < 2 else 12)),
            min_x, min_y, box_w, box_h,
            tuple((k, v) for k, v in sorted(rects.items())),
            today_cnt, total_cnt, goal, binds_on, sec_today,
            opacity, radius_pct, acc_hex, bg_hex,
            n_text, n_acc, n_bg, notify_info["seq"], n_age_step if not is_edit else 0,
            is_edit, self._drag_wkey,
            int(now_t * 20),
        )

        if not self._visible:
            user32.ShowWindow(self.hwnd, 8)
            self._visible = True

        user32.SetWindowPos(self.hwnd, -1, min_x, min_y, box_w, box_h, 0x0010 | 0x0040)

        if sig == self._last_render_sig:
            return
        self._last_render_sig = sig

        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = box_w
        bmi.biHeight = -box_h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old_bmp = gdi32.SelectObject(hdc_mem, hbmp)

        g = ctypes.c_void_p()
        gdiplus.GdipCreateFromHDC(hdc_mem, ctypes.byref(g))
        gdiplus.GdipSetSmoothingMode(g, 4)
        gdiplus.GdipSetTextRenderingHint(g, 5)
        gdiplus.GdipGraphicsClear(g, 0x00000000)

        fam = ctypes.c_void_p()
        gdiplus.GdipCreateFontFamilyFromName("Segoe UI", None, ctypes.byref(fam))

        for index, (wkey, wdef, wc) in enumerate(active_widgets):
            px, py, w, h, scl = rects[wkey]
            lx = float(px - min_x)
            ly = float(py - min_y)
            fw = float(w)
            fh = float(h)

            is_notif = (wkey == "notify")
            cur_acc = n_acc if is_notif else acc_hex
            cur_bg = n_bg if is_notif else bg_hex

            alpha_mult = 1.0
            if is_notif and not is_edit and notify_info["seq"] > 0:
                age = now_t - notify_info["ts"]
                if age < 0.25:
                    alpha_mult = max(0.05, age / 0.25)
                elif age > n_dur - 0.35:
                    alpha_mult = max(0.0, (n_dur - age) / 0.35)

            slide = 0.0
            intro = max(0.0, min(1.0, (now_t - self._shown_at - index * 0.07) / 0.4))
            if not is_edit:
                alpha_mult *= intro
                ly += (1 - intro) ** 3 * 16
                if is_notif:
                    slide = (1 - min(1.0, (now_t - notify_info["ts"]) / 0.4)) ** 3 * fw * 0.3
                    lx += slide
            eff_opacity = int(opacity * alpha_mult)
            rad = (fh / 2.0) * (radius_pct / 100.0)
            if wkey == "w_uid":
                rad = 22.0 * scl * (radius_pct / 100.0)

            for grow, strength in ((4.0, 0.12), (2.0, 0.22)):
                _fill(g, lx - grow / 2, ly + grow, fw + grow, fh, rad + grow / 2, _argb("#000000", int(eff_opacity * strength)))
            _fill(g, lx - 1.5 * scl, ly - 1.5 * scl, fw + 3.0 * scl, fh + 3.0 * scl, rad + 1.5 * scl, _argb(cur_acc, int(eff_opacity * 0.14)))
            path_bg = _round_rect_path(lx, ly, fw, fh, rad)
            brush_bg = ctypes.c_void_p()
            gdiplus.GdipCreateSolidFill(_argb(cur_bg, eff_opacity), ctypes.byref(brush_bg))
            gdiplus.GdipFillPath(g, brush_bg, path_bg)
            gdiplus.GdipDeleteBrush(brush_bg)

            gdiplus.GdipSetClipPath(g, path_bg, 0)
            _fill(g, lx, ly, fw, fh * 0.48, 0, _argb("#ffffff", int(eff_opacity * (0.14 if (wkey == "w_ai" and ai_hov) else 0.065))))
            _fill(g, lx, ly, fw * 0.55, fh, 0, _argb(cur_acc, int(eff_opacity * (0.22 if (wkey == "w_ai" and ai_hov) else 0.09))))
            if wkey == "w_today":
                _fill(g, lx, ly + fh - 4 * scl, fw * self._prog, 4 * scl, 0, _argb(cur_acc, eff_opacity))
                shine = (now_t * 0.45) % 1.6
                if shine < 1:
                    _fill(g, lx + fw * self._prog * shine - 12 * scl, ly + fh - 4 * scl, 24 * scl, 4 * scl, 2 * scl,
                          _argb("#ffffff", int(eff_opacity * 0.7)))
            if wkey in ("w_today", "w_prog", "w_left", "w_total") and now_t - self._bump_at < 1.2:
                _fill(g, lx, ly, fw, fh, 0, _argb(cur_acc, int(eff_opacity * 0.5 * (1 - (now_t - self._bump_at) / 1.2))))
            gdiplus.GdipResetClip(g)

            if wkey == "w_prog":
                pct_val = self._prog
                fill_w = fw * pct_val
                if fill_w > 1.0:
                    gdiplus.GdipSetClipPath(g, path_bg, 0)
                    brush_fill = ctypes.c_void_p()
                    gdiplus.GdipCreateSolidFill(_argb(cur_acc, int(eff_opacity * 0.42)), ctypes.byref(brush_fill))
                    path_fill = _round_rect_path(lx, ly, fill_w, fh, 0)
                    gdiplus.GdipFillPath(g, brush_fill, path_fill)
                    gdiplus.GdipDeletePath(path_fill)
                    gdiplus.GdipDeleteBrush(brush_fill)

                    pen_bar = ctypes.c_void_p()
                    gdiplus.GdipCreatePen1(_argb(cur_acc, eff_opacity), 2.5 * scl, 2, ctypes.byref(pen_bar))
                    path_line = _round_rect_path(lx + fill_w - 1.5 * scl, ly, 2.5 * scl, fh, 0)
                    gdiplus.GdipDrawPath(g, pen_bar, path_line)
                    gdiplus.GdipDeletePath(path_line)
                    gdiplus.GdipDeletePen(pen_bar)
                    gdiplus.GdipResetClip(g)

            if is_edit:
                border_color = _argb("#ffffff", 240)
            elif wkey == "w_ai" and ai_hov:
                border_color = _argb("#ffffff", 230)
            else:
                border_color = _argb(cur_acc, eff_opacity)

            border_w = (2.0 if (self._drag_wkey == wkey or (wkey == "w_ai" and ai_hov)) else 1.35) * scl
            pen_border = ctypes.c_void_p()
            gdiplus.GdipCreatePen1(border_color, border_w, 2, ctypes.byref(pen_border))
            gdiplus.GdipDrawPath(g, pen_border, path_bg)
            if not is_edit:
                _shine(g, path_bg, lx, ly, fw, fh, scl, cur_acc, eff_opacity, now_t, index)
            gdiplus.GdipDeletePen(pen_border)
            gdiplus.GdipDeletePath(path_bg)

            f_bold = ctypes.c_void_p()
            f_big = ctypes.c_void_p()
            f_small = ctypes.c_void_p()
            gdiplus.GdipCreateFont(fam, 15.0 * scl, 1, 2, ctypes.byref(f_bold))
            gdiplus.GdipCreateFont(fam, 16.5 * scl, 1, 2, ctypes.byref(f_big))
            gdiplus.GdipCreateFont(fam, 13.0 * scl, 0, 2, ctypes.byref(f_small))

            br_white = ctypes.c_void_p()
            br_mute = ctypes.c_void_p()
            br_acc = ctypes.c_void_p()
            br_soft_acc = ctypes.c_void_p()
            gdiplus.GdipCreateSolidFill(_argb("#ffffff", eff_opacity), ctypes.byref(br_white))
            gdiplus.GdipCreateSolidFill(_argb("#d8d2e0", eff_opacity), ctypes.byref(br_mute))
            gdiplus.GdipCreateSolidFill(_argb(cur_acc, eff_opacity), ctypes.byref(br_acc))
            gdiplus.GdipCreateSolidFill(_argb(_tint(cur_acc), eff_opacity), ctypes.byref(br_soft_acc))

            if wkey == "w_today":
                left = goal - today_cnt
                rest_txt = _words_left(left) if left > 0 else "cel osiągnięty!"
                cnt_str = str(today_cnt)
                pad = 16.0 * scl
                w_rep = 66.0 * scl
                w_num = max(22.0, len(cnt_str) * 12.5 + 8.0) * scl
                _draw_text(g, "Reporty", f_bold, br_white, lx + pad, ly, w_rep, fh, align=0, valign=1)
                _draw_text(g, cnt_str, f_bold, br_soft_acc, lx + pad + w_rep, ly, w_num, fh, align=1, valign=1)
                _draw_text(
                    g,
                    rest_txt,
                    f_small,
                    br_soft_acc,
                    lx + pad + w_rep + w_num + 4 * scl,
                    ly,
                    max(40.0 * scl, fw - pad * 2 - w_rep - w_num - 4 * scl),
                    fh,
                    align=0,
                    valign=1,
                )

            elif wkey == "w_ai":
                badge_d = 24.0 * scl
                bx = lx + 11.0 * scl
                by = ly + (fh - badge_d) / 2.0
                gdiplus.GdipFillEllipse(g, br_acc, bx, by, badge_d, badge_d)
                _draw_text(g, "AI", f_small, br_white, bx, by, badge_d, badge_d, align=1, valign=1)
                _draw_text(
                    g,
                    "Asystent AI",
                    f_bold,
                    br_white,
                    bx + badge_d + 8 * scl,
                    ly,
                    fw - badge_d - 24 * scl,
                    fh,
                    align=0,
                    valign=1,
                )

            elif wkey == "w_left":
                left = goal - today_cnt
                txt = _words_left(left) if left > 0 else "Cel zrobiony!"
                _draw_text(g, txt, f_bold, br_soft_acc, lx + 10 * scl, ly, fw - 20 * scl, fh, align=1, valign=1)

            elif wkey == "w_prog":
                pct_int = min(100, int(round(today_cnt / float(goal) * 100)))
                _draw_text(g, f"Cel: {today_cnt}/{goal}", f_small, br_mute, lx + 14 * scl, ly, fw * 0.65, fh, align=0, valign=1)
                _draw_text(g, f"{pct_int}%", f_bold, br_white, lx + fw * 0.55, ly, fw * 0.45 - 14 * scl, fh, align=2, valign=1)

            elif wkey == "w_status":
                dot_d = 9.0 * scl
                dot_x = lx + 16 * scl
                dot_y = ly + (fh - dot_d) / 2.0
                br_dot = ctypes.c_void_p()
                gdiplus.GdipCreateSolidFill(_argb("#43d9a3" if binds_on else "#ff6b5e", eff_opacity), ctypes.byref(br_dot))
                gdiplus.GdipFillEllipse(g, br_dot, dot_x, dot_y, dot_d, dot_d)
                gdiplus.GdipDeleteBrush(br_dot)
                _draw_text(
                    g,
                    "Bindy ON" if binds_on else "Bindy OFF",
                    f_bold,
                    br_white,
                    dot_x + dot_d + 8 * scl,
                    ly,
                    fw - dot_d - 28 * scl,
                    fh,
                    align=0,
                    valign=1,
                )

            elif wkey == "w_uid":
                _draw_uid(g, fam, uid_info, lx, ly, fw, fh, scl, cur_acc, eff_opacity, hover)

            elif wkey == "w_total":
                _draw_text(g, "Łącznie:", f_small, br_mute, lx + 14 * scl, ly, fw * 0.55, fh, align=0, valign=1)
                _draw_text(g, str(total_cnt), f_bold, br_white, lx + fw * 0.45, ly, fw * 0.55 - 14 * scl, fh, align=2, valign=1)

            elif wkey == "w_time":
                hh = sec_today // 3600
                mm = (sec_today // 60) % 60
                ss = sec_today % 60
                _draw_text(g, f"{hh:02d}:{mm:02d}:{ss:02d}", f_big, br_white, lx + 8 * scl, ly, fw - 16 * scl, fh, align=1, valign=1)

            elif wkey == "notify":
                bd = fh - 18.0 * scl
                bx = lx + 10.0 * scl
                by = ly + (fh - bd) / 2.0
                gdiplus.GdipFillEllipse(g, br_acc, bx, by, bd, bd)
                _draw_text(g, "+1", f_big, br_white, bx, by, bd, bd, align=1, valign=1)

                tx = bx + bd + 12.0 * scl
                tw = fw - bd - 28.0 * scl
                if is_edit:
                    sub_txt = "Powiadomienie (przeciągnij myszką)"
                else:
                    g_part = f" / {notify_info['goal']}" if notify_info.get("goal") else ""
                    sub_txt = f"Dziś: {notify_info.get('today', today_cnt)}{g_part} · {notify_info.get('name', 'Reporty')}"
                _draw_text(g, n_text, f_bold, br_white, tx, ly + 8 * scl, tw, fh * 0.46, align=0, valign=2)
                _draw_text(g, sub_txt, f_small, br_mute, tx, ly + fh * 0.48, tw, fh * 0.42, align=0, valign=0)

            gdiplus.GdipDeleteFont(f_bold)
            gdiplus.GdipDeleteFont(f_big)
            gdiplus.GdipDeleteFont(f_small)
            gdiplus.GdipDeleteBrush(br_white)
            gdiplus.GdipDeleteBrush(br_mute)
            gdiplus.GdipDeleteBrush(br_acc)
            gdiplus.GdipDeleteBrush(br_soft_acc)

        gdiplus.GdipDeleteFontFamily(fam)
        gdiplus.GdipDeleteGraphics(g)

        pt_dst = POINT(min_x, min_y)
        sz_wnd = SIZE(box_w, box_h)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)

        user32.UpdateLayeredWindow(
            self.hwnd,
            hdc_screen,
            ctypes.byref(pt_dst),
            ctypes.byref(sz_wnd),
            hdc_mem,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            2,
        )

        gdi32.SelectObject(hdc_mem, old_bmp)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)


hud_engine = NativeHudEngine()


def overlay_thread_main():
    try:
        hud_engine.create_window()
    except Exception:
        log.exception("Nie udało się utworzyć natywnego okna nakładki")
        return

    msg = wintypes.MSG()
    PM_REMOVE = 0x0001
    while True:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        try:
            hud_engine.render_frame()
        except Exception:
            log.exception("Błąd renderowania klatki HUD")
        time.sleep(0.03)


# ============================================================
# WYSYŁANIE TEKSTU / INSTANTÓW / SEKWENCJI
# ============================================================


def get_steps_to_run(b: dict) -> list[str]:
    texts = [t.strip() for t in b.get("t", []) if t and t.strip()]
    if not texts:
        return []
    if b.get("seq", False):
        return texts
    return [random.choice(texts)]


def replace_text(length: int, b: dict):
    steps = get_steps_to_run(b)
    delay_sec = max(0.05, int(b.get("delay", 700)) / 1000.0)
    try:
        if not steps:
            return
        time.sleep(0.04)
        for _ in range(length):
            keyboard.send("backspace")
            time.sleep(0.006)

        paste_text(steps[0])

        for step in steps[1:]:
            time.sleep(0.05)
            keyboard.send("enter")
            time.sleep(delay_sec)
            keyboard.send("t")
            time.sleep(0.16)
            paste_text(step)
    except Exception:
        log.exception("replace_text")
    finally:
        set_busy(False)


def send_instant(b: dict):
    steps = get_steps_to_run(b)
    delay_sec = max(0.05, int(b.get("delay", 700)) / 1000.0)
    auto_enter = b.get("enter", True)
    try:
        if not steps:
            return
        for idx, step in enumerate(steps):
            if idx > 0:
                time.sleep(delay_sec)
            time.sleep(0.03)
            keyboard.send("t")
            time.sleep(0.16)
            paste_text(step)
            if auto_enter or idx < len(steps) - 1:
                time.sleep(0.04)
                keyboard.send("enter")
    except Exception:
        log.exception("send_instant")
    finally:
        set_busy(False)


def fire(key: str) -> bool:
    global buf
    if is_busy() or capturing or not state["on"]:
        return False
    if state["gameOnly"] and not in_game():
        return False

    for b in state["instant"]:
        texts = [t for t in b.get("t", []) if t.strip()]
        if b.get("k") == key and texts:
            set_busy(True)
            buf = ""
            try:
                record(key)
                threading.Thread(
                    target=send_instant,
                    args=(b.copy(),),
                    daemon=True,
                    name="instant",
                ).start()
            except Exception:
                set_busy(False)
                log.exception("fire thread start")
            return True
    return False


# ============================================================
# PANEL ADMINA
# ============================================================


def autofill():
    win = panel_window
    data = load_login()
    if not win or not data:
        return
    try:
        host = urlparse(state["panel"]).hostname
        url = urlparse(win.get_current_url() or "")
        if url.scheme != "https" or url.hostname != host:
            return

        js = """
        (() => {
          const d = %s, host = %s;
          let n = 0;
          const put = (el, v) => {
            if (!el || el.value) return;
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);
            el.dispatchEvent(new Event('input', {bubbles: true}));
          };
          const t = setInterval(() => {
            const p = document.querySelector('input[type=password]');
            if (p && location.hostname === host) {
              put((p.form || document).querySelector('input[type=email],input[type=text],input:not([type])'), d.email);
              put(p, d.password);
            }
            if (++n > 20) clearInterval(t);
          }, 500);
        })()
        """ % (json.dumps(data), json.dumps(host))
        win.evaluate_js(js)
    except Exception:
        log.exception("autofill")


def panel_loop():
    u = ctypes.windll.user32
    last = None
    while True:
        time.sleep(0.25)
        try:
            if not panel_window or state.get("panelMode") != "inside":
                last = None
                continue

            main = u.FindWindowW(None, "Binder - Majestic RP")
            h = u.FindWindowExW(main, None, None, "Admin Panel") or u.FindWindowW(None, "Admin Panel")
            if not main or not h:
                continue

            if u.GetParent(h) != main:
                style = u.GetWindowLongW(h, -16)
                u.SetWindowLongW(h, -16, (style & ~0x80C40000) | 0x40000000)
                u.SetParent(h, main)
                last = None

            r = wintypes.RECT()
            u.GetClientRect(main, ctypes.byref(r))
            now = (h, view[0], view[1], r.right, r.bottom)
            if now != last:
                last = now
                if view[0]:
                    u.SetWindowPos(h, 0, 0, view[1], r.right, r.bottom - view[1], 0x60)
                else:
                    u.ShowWindow(h, 0)
        except Exception:
            log.exception("panel_loop")


def reload_panel():
    if panel_window:
        try:
            panel_window.evaluate_js("location.reload()")
        except Exception:
            log.exception("reload_panel")


# ============================================================
# OBSŁUGA KLAWIATURY I MYSZY
# ============================================================


def on_key(e):
    global buf, buf_last_time, capturing

    if is_busy():
        return

    n = e.name or ""

    if n.lower() == "f5" and panel_window and own_window():
        threading.Thread(target=reload_panel, daemon=True).start()
        return

    if n.lower() == "f6" and not capturing:
        with lock:
            state["on"] = not state["on"]
            is_on = state["on"]
            atomic_json_write(DATA_FILE, state)
        log.info("Bindy: %s", "ON" if is_on else "OFF")
        threading.Thread(
            target=lambda: winsound.Beep(950 if is_on else 450, 90),
            daemon=True,
        ).start()
        return

    global chat_open
    if n.lower() == "t" and not chat_open:
        chat_open = in_game()
    elif n in ("enter", "esc"):
        chat_open = False

    now = time.time()
    if now - buf_last_time > BUF_TIMEOUT:
        buf = ""
    buf_last_time = now

    if n == "space":
        if state["on"] and (not state["gameOnly"] or in_game()):
            for b in sorted(state["binds"], key=lambda b: -len(b["p"] + b["c"])):
                trig = (b["p"] + b["c"]).lower()
                texts = [t for t in b["t"] if t.strip()]
                if b["c"] and texts and buf.lower().endswith(trig):
                    set_busy(True)
                    try:
                        record(trig)
                        threading.Thread(
                            target=replace_text,
                            args=(len(trig) + 1, b.copy()),
                            daemon=True,
                            name="replace",
                        ).start()
                    except Exception:
                        set_busy(False)
                        log.exception("replace thread start")
                    break
        buf = ""
    elif n == "backspace":
        if keyboard.is_pressed("ctrl"):
            buf = ""
        else:
            buf = buf[:-1]
    elif len(n) == 1:
        buf = (buf + n)[-40:]
    elif n not in ("shift", "right shift", "caps lock"):
        buf = ""


def typing_key(name: str) -> bool:
    """Klawisze, które wpisują tekst lub sterują czatem - nie odpalamy ich przy otwartym czacie."""
    return not (name.startswith(("Numpad", "Mouse")) or (name[:1] == "F" and name[1:].isdigit()))


def watch_keys():
    down = set()
    while True:
        try:
            for name in {b.get("k") for b in state["instant"]}:
                vk = uid_catcher.KEYS.get(name)
                if not vk:
                    continue
                pressed = bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
                on_release = 0xA0 <= vk <= 0xA5  # Shift/Ctrl/Alt zepsułyby wklejanie
                if pressed == (vk in down):
                    continue
                down.symmetric_difference_update({vk})
                if pressed != on_release and not (chat_open and typing_key(name)):
                    fire(name)
        except Exception:
            log.exception("watch_keys")
        time.sleep(0.015)


# ============================================================
# UBRANIA RZĄDOWE (pobieranie z Majestic Wiki)
# ============================================================

CLOTHES_BASE = "https://wiki.gta5majestic.com/pl/clothes"
CLOTHES_GENDERS = ("male", "female")
CLOTHES_CATS = (
    ("top", "Góra"), ("legs", "Dół"), ("undershirt", "Podkoszulki"), ("shoes", "Obuwie"),
    ("watch", "Zegarki"), ("mask", "Maski"), ("decal", "Naszywki"), ("accessory", "Akcesoria"),
    ("head", "Nakrycie głowy"), ("bag", "Plecaki"), ("glasses", "Okulary"), ("ear", "Uszy"),
    ("gloves", "Rękawice"),
)
CL_LOCK = threading.Lock()
CL_STATE = {"running": False, "done": 0, "total": 0, "msg": "", "error": ""}

_CL_A = re.compile(
    r'<a\b[^>]*?href="([^"]*?/clothes/(male|female)/([a-z]+)/(\d+)([^"]*))"[^>]*>(.*?)</a>',
    re.S | re.I,
)
_CL_IMG = re.compile(r"<img\b[^>]*>", re.I)
_CL_HASH = re.compile(r"clothesImages(?:/|%2F)([0-9a-fA-F]+)\.webp")
_CL_ALT = re.compile(r'alt="([^"]*)"')
_CL_TEX = re.compile(r"[?&;]texture=(\d+)")
_CL_TAGS = re.compile(r"<[^>]+>")
_CL_CATWORDS = re.compile(
    r"\s(?:Góra|Dół|Podkoszulki|Obuwie|Godzina|Maski|Naszywki|Akcesoria|Nakrycie głowy|"
    r"Plecaki|Przygotowane|Uszy|Rękawice|Zegarki|Okulary)\s"
)


def clothes_load():
    return safe_json_load(CLOTHES_FILE, {"updated": 0, "items": [], "info": {}})


def _clothes_fetch(url):
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
                "Accept-Language": "pl-PL,pl;q=0.9",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(1 + attempt)
    raise last


def _clothes_meta(html_text):
    text = " ".join(_CL_TAGS.sub(" ", html_text).split())
    t = re.search(r"Znaleziono\s*na\s*temat\s*(\d+)", text)
    p = re.search(r"Strona\s*(\d+)\s*z\s*(\d+)", text)
    return (int(t.group(1)) if t else None), (int(p.group(2)) if p else 1)


def _clothes_parse(html_text):
    raw = {}
    for m in _CL_A.finditer(html_text):
        _href, gender, cat, cid, tail, inner = m.groups()
        it = raw.setdefault((gender, cat, cid), {"tx": {}, "txt": []})
        tm = _CL_TEX.search(tail)
        tex = int(tm.group(1)) if tm else 0
        if "variant=" not in tail:
            for tag in _CL_IMG.findall(inner):
                hm = _CL_HASH.search(tag)
                if not hm:
                    continue
                am = _CL_ALT.search(tag)
                alt = html_lib.unescape(am.group(1)).strip() if am else ""
                it["tx"].setdefault(tex, (alt, hm.group(1)))
        text = " ".join(html_lib.unescape(_CL_TAGS.sub(" ", inner)).split())
        if text and not re.fullmatch(r"\+\d+", text):
            it["txt"].append(text)

    out = []
    for (gender, cat, cid), it in raw.items():
        tx, txt = it["tx"], it["txt"]
        texs = sorted(tx)
        name = tx[texs[0]][0] if texs else ""
        if not name and txt:
            name = min(txt, key=len)
            s = " " + name + " "
            cm = _CL_CATWORDS.search(s)
            if cm and cm.start() > 3:
                name = s[:cm.start()].strip()
            words = name.split()
            if len(words) % 2 == 0 and words[:len(words) // 2] == words[len(words) // 2:]:
                name = " ".join(words[:len(words) // 2])
        out.append({
            "g": gender[0], "c": cat, "i": int(cid), "n": name or "#" + cid,
            "t": tx[texs[0]][1] if texs else "",
            "v": [[tt, tx[tt][0], tx[tt][1]] for tt in texs],
        })
    return out


def _clothes_scrape_cat(gender, cat, page_param):
    url = f"{CLOTHES_BASE}/{gender}/{cat}?filters=stateAllowed"
    first = _clothes_fetch(url)
    total, pages = _clothes_meta(first)
    found = {it["i"]: it for it in _clothes_parse(first)}
    p = 2
    while p <= min(pages, 80):
        got = None
        names = [page_param[0]] if page_param[0] else ["page", "p", "strona"]
        for pname in names:
            chunk = _clothes_parse(_clothes_fetch(f"{url}&{pname}={p}"))
            new = [it for it in chunk if it["i"] not in found]
            if new:
                page_param[0] = pname
                got = new
                break
        if not got:
            log.warning("Ubrania: %s/%s – brak nowych pozycji na stronie %s", gender, cat, p)
            break
        for it in got:
            found[it["i"]] = it
        p += 1
    return list(found.values()), total


def _clothes_worker():
    try:
        combos = [(g, c, l) for g in CLOTHES_GENDERS for c, l in CLOTHES_CATS]
        with CL_LOCK:
            CL_STATE.update(running=True, done=0, total=len(combos), msg="Start…", error="")
        prev = clothes_load()
        all_items, info, page_param = [], {}, [None]
        for n, (g, c, label) in enumerate(combos):
            with CL_LOCK:
                CL_STATE.update(done=n, msg=f"{label} ({'mężczyzna' if g == 'male' else 'kobieta'})")
            key = f"{g[0]}/{c}"
            try:
                items, total = _clothes_scrape_cat(g, c, page_param)
            except Exception as e:
                log.exception("Ubrania: błąd %s", key)
                old = [x for x in prev.get("items", []) if x.get("g") == g[0] and x.get("c") == c]
                all_items.extend(old)
                info[key] = prev.get("info", {}).get(key, [len(old), None])
                continue
            all_items.extend(items)
            info[key] = [len(items), total]
            if total is not None and len(items) < total:
                log.warning("Ubrania: %s – pobrano %s z %s", key, len(items), total)
        if not all_items:
            raise RuntimeError("Nie pobrano żadnych ubrań – sprawdź połączenie z internetem.")
        atomic_json_write(CLOTHES_FILE, {"updated": time.time(), "items": all_items, "info": info})
        with CL_LOCK:
            CL_STATE.update(done=len(combos), msg=f"Gotowe: {len(all_items)} ubrań")
    except Exception as e:
        log.exception("clothes_refresh")
        with CL_LOCK:
            CL_STATE["error"] = str(e)
    finally:
        with CL_LOCK:
            CL_STATE["running"] = False


def clothes_start_refresh():
    with CL_LOCK:
        if CL_STATE["running"]:
            return True
        CL_STATE.update(running=True, done=0, total=0, msg="Łączenie…", error="")
    threading.Thread(target=_clothes_worker, daemon=True, name="clothes").start()
    return True


def restart_app():
    """Uruchamia binder od nowa (po aktualizacji)."""
    try:
        keep_stats()
        if _instance_mutex:  # bez tego nowa kopia uznałaby, że binder już działa
            ctypes.windll.kernel32.CloseHandle(_instance_mutex)
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], cwd=str(BASE_DIR))
    except Exception:
        log.exception("restart_app")
    hard_exit()


class Api:
    def update_check(self):
        return updater.check(APP_VERSION)

    def update_install(self):
        try:
            tag = updater.install(APP_VERSION)
        except Exception as e:
            log.exception("update_install")
            return {"ok": False, "error": str(e)}
        log.info("Zainstalowano aktualizację %s", tag)
        threading.Timer(1.5, restart_app).start()
        return {"ok": True, "tag": tag}

    def load(self):
        return state

    def stats(self):
        with lock:
            return dict(ST, seconds=ST["time"].get(time.strftime("%Y-%m-%d"), 0))

    def change(self, cid, what, ts=0):
        with lock:
            log_list = ST["log"].setdefault(cid, [])
            today = time.strftime("%Y-%m-%d")
            if what == "add":
                log_list.append(time.time())
            elif what == "sub" and log_list:
                log_list.pop()
            elif what == "del" and ts in log_list:
                log_list.remove(ts)
            elif what == "today":
                log_list[:] = [
                    t for t in log_list
                    if time.strftime("%Y-%m-%d", time.localtime(t)) != today
                ]
            elif what == "all":
                log_list.clear()
            keep_stats()
        return self.stats()

    def get_on(self):
        return bool(state.get("on", True))

    def get_bg(self):
        if BG_FILE.exists():
            try:
                return BG_FILE.read_text(encoding="utf-8")
            except Exception:
                log.exception("get_bg")
        return ""

    def set_bg(self, data):
        try:
            BG_FILE.write_text(data, encoding="utf-8")
        except Exception:
            log.exception("set_bg")

    def clothes_get(self):
        return clothes_load()

    def clothes_refresh(self):
        return clothes_start_refresh()

    def clothes_status(self):
        with CL_LOCK:
            return dict(CL_STATE)

    # --- ASYSTENT AI ---
    def ai_ask(self, question):
        return ask_gemini(question, include_uid=True)

    def ai_paste_game(self, cmd):
        focus_game_and_paste(cmd, send_enter=False)
        return True

    def set_ai_key(self, key):
        save_ai_key(key)
        return bool(load_ai_key())

    def has_ai_key(self):
        return bool(load_ai_key())

    def clear_ai_key(self):
        clear_ai_key()
        return True

    def open_ai_popup(self):
        open_ai_popup()
        return True

    def close_ai_popup(self):
        close_ai_popup()
        return True

    def ai_popup_init(self):
        uinfo = uid_catcher.info()
        scanned_at = uinfo.get("scanned", 0)
        valid_uid = scanned_at and (time.time() - scanned_at) <= 60.0 and uinfo.get("uid")
        with lock:
            c = state["hudcfg"]
            return {
                "acc": c.get("acc", "#ff2d6a"),
                "bg": c.get("bg", "#140b10"),
                "uid": uinfo.get("uid", "") if valid_uid else "",
                "nick": uinfo.get("nick", "") if valid_uid else "",
            }

    def notify_test(self):
        push_notify()

    def hud_edit(self, on):
        global edit_mode
        edit_mode = bool(on)
        return edit_mode

    def hud_live(self, patch):
        with lock:
            cfg = state["hudcfg"]
            for k, v in (patch or {}).items():
                if k == "widgets" and isinstance(v, dict):
                    for wk, wv in v.items():
                        if wk in cfg["widgets"] and isinstance(wv, dict):
                            cfg["widgets"][wk].update(wv)
                elif k in cfg:
                    cfg[k] = v
        return True

    def get_widgets(self):
        with lock:
            return {k: v.copy() for k, v in state["hudcfg"]["widgets"].items()}

    def widget_commit(self):
        with lock:
            atomic_json_write(DATA_FILE, state)
            return {k: v.copy() for k, v in state["hudcfg"]["widgets"].items()}

    def screen_info(self):
        return {
            "vx": user32.GetSystemMetrics(76),
            "vy": user32.GetSystemMetrics(77),
            "w": max(800, user32.GetSystemMetrics(78)),
            "h": max(600, user32.GetSystemMetrics(79)),
        }

    def hud_reset_pos(self):
        fresh = default_widgets()
        with lock:
            for wk, wv in fresh.items():
                cur_w = state["hudcfg"]["widgets"].get(wk, {})
                cur_w["x"] = wv["x"]
                cur_w["y"] = wv["y"]
                cur_w["scale"] = 100
                state["hudcfg"]["widgets"][wk] = cur_w
            atomic_json_write(DATA_FILE, state)
            return {k: v.copy() for k, v in state["hudcfg"]["widgets"].items()}

    def open_panel(self):
        global panel_window
        if panel_window:
            if state["panelMode"] == "window":
                try:
                    panel_window.restore()
                    panel_window.show()
                except Exception:
                    log.exception("open_panel restore")
            return

        url = state.get("panel", "")
        if not url.startswith("https://"):
            log.warning("Nieprawidłowy URL panelu: %s", url)
            return

        inside = state["panelMode"] == "inside"
        try:
            panel_window = webview.create_window(
                "Admin Panel",
                url,
                width=1200,
                height=800,
                frameless=inside,
                easy_drag=False,
            )
            panel_window.events.loaded += autofill

            def closed():
                global panel_window
                panel_window = None

            panel_window.events.closed += closed
        except Exception:
            log.exception("open_panel create")

    def panel_view(self, show, top):
        view[0] = bool(show)
        view[1] = int(top)

    def panel_reset(self):
        global panel_window
        if panel_window:
            try:
                panel_window.destroy()
            except Exception:
                log.exception("panel_reset")
            panel_window = None

    def panel_reload(self):
        reload_panel()

    def set_login(self, email, password):
        try:
            save_login(email, password)
        except Exception:
            log.exception("set_login")

    def get_email(self):
        data = load_login()
        return data["email"] if data else ""

    def clear_login(self):
        clear_login()

    def uid_edit(self):
        uid_catcher.edit_area()

    def uid_status(self):
        return uid_catcher.status(state.get("uid", {}))

    def uid_history(self):
        return uid_catcher.history()

    def uid_copy(self, text):
        _set_clipboard_text(str(text))

    def uid_cfg(self):
        return state.get("uid", {})

    def grab_key(self):
        """Czeka na naciśnięcie klawisza; '' gdy Esc albo brak reakcji."""
        global capturing
        capturing = True
        u = ctypes.windll.user32
        blocked = {"F5", "F6", "T"}
        try:
            time.sleep(0.25)
            u_keys = {n: v for n, v in uid_catcher.KEYS.items() if n not in blocked and n != "Alt"}
            old = {n for n, v in u_keys.items() if u.GetAsyncKeyState(v) & 0x8000}
            end = time.time() + 8
            while time.time() < end:
                if u.GetAsyncKeyState(0x1B) & 0x8000:
                    break
                now = {n for n, v in u_keys.items() if u.GetAsyncKeyState(v) & 0x8000}
                if now - old:
                    return sorted(now - old)[0]
                old &= now
                time.sleep(0.015)
            return ""
        finally:
            threading.Timer(0.3, self.capture, args=(False,)).start()

    def capture(self, on):
        global capturing
        capturing = bool(on)

    def save(self, new):
        global state
        with lock:
            state = new
            atomic_json_write(DATA_FILE, state)
        return True

    def export_binds(self):
        try:
            dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
            if dialog is None:
                dialog = webview.SAVE_DIALOG
            path = webview.windows[0].create_file_dialog(
                dialog,
                save_filename="bindy_export.txt",
                file_types=("Pliki tekstowe (*.txt)",),
            )
            if not path:
                return False
            if isinstance(path, (list, tuple)):
                path = path[0]
            Path(path).write_text(self._export_text(), encoding="utf-8")
            return True
        except Exception:
            log.exception("export_binds")
            return False

    def _export_text(self):
        lines = ["# Bindy tekstowe"]
        for b in state.get("binds", []):
            texts = " | ".join(b.get("t", []))
            lines.append(f"{b.get('p','.')}{b.get('c','')} = {texts}")
        lines.append("")
        lines.append("# Bindy instant")
        for b in state.get("instant", []):
            texts = " | ".join(b.get("t", []))
            lines.append(f"{b.get('k','')} = {texts}")
        return "\n".join(lines)


# ============================================================
# INTERFEJS (HTML)
# ============================================================

HTML = r"""<!doctype html><meta charset="utf-8">
<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');
:root{
  --bg:#07060c;
  --panel:#14121c;
  --panel-solid:#14121c;
  --line:#2a2638;
  --text:#f1eef8;
  --mute:#8b86a0;
  --acc:#ff2d6a;
  --acc2:#9b7bff;
  --good:#43d9a3;
  --bad:#ff6b5e;
}
*{box-sizing:border-box;font-family:Poppins,'Segoe UI',sans-serif}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);overflow:hidden}
body{font-size:14px}

/* ===== DRZEWKO: pan + drag + pełna synchronizacja z motywem ===== */
#home{
  position:fixed;inset:0;overflow:hidden;
  background:
    radial-gradient(ellipse 46% 54% at 50% 72%, color-mix(in srgb, var(--acc) 22%, transparent), transparent 68%),
    radial-gradient(ellipse 85% 65% at 50% 38%, color-mix(in srgb, var(--bg) 82%, var(--acc) 18%), var(--bg));
  z-index:5;
  animation: homeFadeIn .6s ease-out both;
  cursor:grab;
  transition: background .25s ease;
}
body.hasbg #home{
  background:
    radial-gradient(ellipse 46% 54% at 50% 72%, color-mix(in srgb, var(--acc) 24%, transparent), transparent 68%),
    radial-gradient(ellipse 85% 65% at 50% 38%, color-mix(in srgb, var(--bg) 55%, transparent), color-mix(in srgb, var(--bg) 82%, transparent));
}
#home.hidden{display:none}
#home.panning{cursor:grabbing}
#home.dragging-node{cursor:grabbing}
#viewport{
  position:absolute;inset:0;
  transform-origin:0 0;
  will-change:transform;
}
#tree{
  position:relative;width:1600px;height:1100px;
  margin:0;left:0;top:0;
}
#lines{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
#lines path{
  fill:none;
  stroke:color-mix(in srgb, var(--acc) 32%, rgba(255,255,255,.22));
  stroke-width:2.25;
  stroke-linecap:round;
  stroke-linejoin:round;
  stroke-dasharray:800;
  stroke-dashoffset:800;
  animation: lineDraw 1.05s ease-out forwards;
  transition: stroke .2s ease;
}
#lines .trunk{
  stroke:color-mix(in srgb, var(--acc) 68%, transparent);
  stroke-width:3.5;
  filter:drop-shadow(0 0 8px color-mix(in srgb, var(--acc) 50%, transparent));
}
#center{
  position:absolute;
  background:color-mix(in srgb, var(--panel-solid) 94%, var(--bg));
  border:1px solid color-mix(in srgb, var(--acc) 55%, transparent);
  padding:14px 40px;border-radius:999px;font-size:26px;font-weight:700;
  letter-spacing:1px;cursor:grab;z-index:3;user-select:none;
  box-shadow:0 0 40px color-mix(in srgb, var(--acc) 38%, transparent), 0 0 80px color-mix(in srgb, var(--acc) 16%, transparent);
  animation: rootIn .55s cubic-bezier(.2,1.2,.4,1) both, centerPulse 2.8s ease-in-out .55s infinite;
  transform:translate(-50%,-50%);
  transition: background .2s, border-color .2s, transform .5s cubic-bezier(.2,1.6,.4,1);
}
#center span{color:var(--acc)}
#center.ready{animation:centerPulse 2.8s ease-in-out infinite}
#center.dragging{cursor:grabbing;transition:background .2s,border-color .2s,transform .14s ease-out}
.branch-label{
  position:absolute;z-index:2;font-size:10px;letter-spacing:1.5px;text-transform:uppercase;
  color:color-mix(in srgb, var(--acc) 45%, var(--mute));
  opacity:0;animation: labelIn .5s ease-out forwards;
  pointer-events:none;font-weight:600;transform:translate(-50%,-120%);
  transition: color .2s;
}
.node{
  position:absolute;display:flex;align-items:center;gap:10px;
  background:color-mix(in srgb, var(--panel-solid) 92%, transparent);
  border:1px solid color-mix(in srgb, var(--acc) 22%, rgba(255,255,255,.08));
  padding:10px 16px 10px 10px;border-radius:999px;cursor:grab;
  transition:border-color .2s,box-shadow .2s,background .2s,transform .5s cubic-bezier(.2,1.6,.4,1);
  z-index:2;backdrop-filter:blur(8px);opacity:0;user-select:none;
  animation: nodeIn .55s cubic-bezier(.2,1.2,.4,1) forwards;
  transform:translate(-50%,-50%);
}
.node:hover{
  border-color:color-mix(in srgb, var(--acc) 65%, transparent);
  box-shadow:0 10px 32px color-mix(in srgb, var(--acc) 28%, transparent), 0 8px 28px rgba(0,0,0,.45);
}
.node.ready{opacity:1;animation:none}
.node.dragging{
  cursor:grabbing;z-index:10;
  border-color:var(--acc);
  box-shadow:0 24px 56px color-mix(in srgb, var(--acc) 42%, transparent), 0 0 0 4px color-mix(in srgb, var(--acc) 14%, transparent);
  transition:border-color .2s,box-shadow .25s,background .2s,transform .14s ease-out;
}
.node .ico{
  width:34px;height:34px;border-radius:12px;display:grid;place-items:center;
  background:var(--acc);color:#fff;flex-shrink:0;
  transition:transform .2s,box-shadow .2s,background .2s;pointer-events:none;
}
.node:hover .ico{
  transform:scale(1.06);
  box-shadow:0 0 14px color-mix(in srgb, var(--acc) 55%, transparent);
}
.node .ico svg{width:18px;height:18px}
.node b{font-size:13px;font-weight:600;display:block;line-height:1.2;pointer-events:none}
.node small{font-size:11px;color:var(--mute);font-weight:400;pointer-events:none}
.junction{
  position:absolute;width:14px;height:14px;border-radius:50%;
  background:color-mix(in srgb, var(--acc) 45%, transparent);
  border:2px solid color-mix(in srgb, var(--acc) 80%, transparent);
  z-index:2;transform:translate(-50%,-50%);opacity:0;cursor:grab;user-select:none;
  animation: dotIn .45s ease-out forwards, dotPulse 2.6s ease-in-out infinite;
  box-shadow:0 0 12px color-mix(in srgb, var(--acc) 40%, transparent);
  transition: background .2s, border-color .2s, transform .5s cubic-bezier(.2,1.6,.4,1);
}
.junction.ready{opacity:1;animation:dotPulse 2.6s ease-in-out infinite}
.junction.dragging{cursor:grabbing;transition:background .2s,border-color .2s,transform .14s ease-out}
#status-pill{
  position:fixed;left:50%;bottom:18px;transform:translateX(-50%);
  display:flex;align-items:center;gap:10px;padding:8px 16px;
  background:color-mix(in srgb, var(--panel-solid) 90%, transparent);
  border:1px solid color-mix(in srgb, var(--acc) 24%, rgba(255,255,255,.08));
  border-radius:999px;font-size:12px;color:var(--mute);z-index:20;
  opacity:0;animation: statusIn .5s ease-out .5s forwards;
  backdrop-filter:blur(8px);
}
#status-pill .on{color:var(--good)} #status-pill .off{color:var(--bad)}
#status-pill button{
  background:transparent;border:1px solid rgba(255,255,255,.12);color:var(--text);
  border-radius:999px;padding:4px 12px;font-size:11px;cursor:pointer;
  transition:border-color .2s,color .2s,transform .15s;
}
#status-pill button:hover{border-color:var(--acc);color:var(--acc)}
#hint{
  position:fixed;top:16px;left:50%;transform:translateX(-50%);
  font-size:11px;color:var(--mute);z-index:20;opacity:.85;
  background:color-mix(in srgb, var(--panel-solid) 82%, transparent);
  padding:6px 14px;border-radius:999px;
  border:1px solid color-mix(in srgb, var(--acc) 18%, rgba(255,255,255,.06));
  pointer-events:none;
}

@keyframes homeFadeIn{from{opacity:0}to{opacity:1}}
@keyframes rootIn{from{opacity:0;transform:translate(-50%,-50%) scale(.85)}to{opacity:1;transform:translate(-50%,-50%) scale(1)}}
@keyframes centerPulse{
  0%,100%{box-shadow:0 0 36px color-mix(in srgb, var(--acc) 35%, transparent), 0 0 70px color-mix(in srgb, var(--acc) 14%, transparent)}
  50%{box-shadow:0 0 52px color-mix(in srgb, var(--acc) 55%, transparent), 0 0 100px color-mix(in srgb, var(--acc) 24%, transparent)}
}
@keyframes nodeIn{from{opacity:0;transform:translate(-50%,-50%) scale(.75)}to{opacity:1;transform:translate(-50%,-50%) scale(1)}}
@keyframes lineDraw{to{stroke-dashoffset:0}}
@keyframes labelIn{from{opacity:0}to{opacity:1}}
@keyframes dotIn{from{opacity:0;transform:translate(-50%,-50%) scale(0)}to{opacity:1;transform:translate(-50%,-50%) scale(1)}}
@keyframes dotPulse{
  0%,100%{box-shadow:0 0 0 0 color-mix(in srgb, var(--acc) 0%, transparent)}
  50%{box-shadow:0 0 0 8px color-mix(in srgb, var(--acc) 18%, transparent)}
}
@keyframes statusIn{from{opacity:0;transform:translateX(-50%) translateY(12px)}to{opacity:1;transform:translateX(-50%) translateY(0)}}
@keyframes up{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}

#splash{position:fixed;inset:0;z-index:100;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;
  background:radial-gradient(circle at 50% 45%,color-mix(in srgb,var(--acc) 22%,var(--bg)),var(--bg) 60%);transition:opacity .6s,transform .6s}
#splash.out{opacity:0;transform:scale(1.12);pointer-events:none}
#splash svg{filter:drop-shadow(0 0 18px color-mix(in srgb,var(--acc) 60%,transparent))}
.ring{stroke-dasharray:110 40;transform-origin:center;animation:spin 3s linear infinite}
.hex{stroke-dasharray:320;stroke-dashoffset:320;animation:lineDraw 1s .1s ease-out forwards}
.bolt{opacity:0;transform-origin:center;animation:pop .5s .8s cubic-bezier(.2,1.8,.4,1) forwards}
#splash .name{font-size:34px;font-weight:700;letter-spacing:8px;opacity:0;animation:up .6s 1s forwards}
#splash .name span{color:var(--acc)}
.load{width:220px;height:5px;border-radius:9px;background:var(--line);overflow:hidden}
.load i{display:block;height:100%;width:0;background:var(--acc);animation:fill 2s .3s ease-in-out forwards}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes pop{from{opacity:0;transform:scale(.3)}to{opacity:1;transform:scale(1)}}
@keyframes fill{to{width:100%}}

/* ===== APP LAYOUT (po wejściu w sekcję) ===== */
#app{display:none;height:100vh;grid-template-rows:auto 1fr;grid-template-columns:300px 1fr}
#app.show{display:grid}
#top{
  grid-column:1/-1;display:flex;align-items:center;gap:12px;
  padding:10px 18px;
  background:color-mix(in srgb, var(--panel-solid) 94%, var(--bg));
  border-bottom:1px solid var(--line);
}
#top .back{
  background:transparent;border:1px solid var(--line);color:var(--text);
  border-radius:999px;padding:8px 14px;cursor:pointer;font-weight:600;
}
#top .back:hover{border-color:var(--acc);color:var(--acc)}
#top .title{font-weight:700;font-size:16px;letter-spacing:.5px}
#top .spacer{flex:1}
#nav-mini{display:flex;gap:4px;flex-wrap:wrap}
.nav-mini{
  padding:7px 12px;border-radius:999px;color:var(--mute);cursor:pointer;
  font-size:12px;border:1px solid transparent;transition:.15s;
}
.nav-mini:hover{color:var(--text);background:var(--panel)}
.nav-mini.sel{color:#fff;background:var(--acc);border-color:var(--acc);font-weight:600}

aside{
  display:flex;flex-direction:column;gap:8px;padding:14px;
  background:color-mix(in srgb, var(--bg) 88%, var(--panel-solid));
  border-right:1px solid var(--line);min-height:0;
}
aside h4{color:var(--acc);font-size:11px;letter-spacing:2px;margin:4px 0}
main{overflow:auto;padding:24px max(24px,calc((100% - 860px)/2));min-height:0}
#list{overflow:auto;flex:1}
.item{
  display:flex;gap:12px;align-items:center;padding:10px 12px;margin-bottom:6px;
  border-radius:14px;background:var(--panel);border:1px solid transparent;cursor:pointer;transition:.15s;
}
.item:hover{transform:translateX(3px)}
.item.sel{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,var(--panel))}
.item .ico2{
  flex:0 0 34px;height:34px;border-radius:10px;
  background:linear-gradient(135deg, var(--acc), color-mix(in srgb, var(--acc) 65%, #fff));
  color:#fff;display:grid;place-items:center;font-weight:700;font-size:13px;
}
.item small{display:block;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

button,.btn{
  background:var(--panel);color:var(--text);border:1px solid var(--line);
  border-radius:999px;padding:9px 16px;cursor:pointer;transition:.15s;
}
button:hover,.btn:hover{border-color:var(--acc)}
.btn-sm{padding:4px 10px;font-size:12px}
.pink{
  background:linear-gradient(135deg, var(--acc), color-mix(in srgb, var(--acc) 72%, #fff));
  border:0;color:#fff;font-weight:700;
}
.pink:hover{box-shadow:0 6px 20px color-mix(in srgb, var(--acc) 40%, transparent)}
.badge-seq{
  display:inline-block;font-size:10px;padding:2px 7px;border-radius:999px;
  background:color-mix(in srgb, var(--acc) 20%, transparent);
  color:var(--acc);border:1px solid color-mix(in srgb, var(--acc) 45%, transparent);
  margin-left:6px;vertical-align:middle;font-weight:600;
}

input:not([type=checkbox]),textarea,select{
  width:100%;background:color-mix(in srgb, var(--bg) 85%, #000);color:var(--text);border:1px solid var(--line);
  border-radius:14px;padding:11px 14px;font-size:14px;outline:none;
}
input:focus,textarea:focus,select:focus{border-color:var(--acc);box-shadow:0 0 0 3px color-mix(in srgb, var(--acc) 18%, transparent)}
input[type=checkbox]{
  appearance:none;width:38px;height:20px;border-radius:20px;background:var(--line);
  vertical-align:middle;position:relative;cursor:pointer;flex-shrink:0;
}
input[type=checkbox]::after{
  content:'';position:absolute;top:3px;left:3px;width:14px;height:14px;
  border-radius:50%;background:#fff;transition:.2s;
}
input[type=checkbox]:checked{background:var(--acc)}
input[type=checkbox]:checked::after{left:21px}
input[type=color]{width:56px!important;height:40px;padding:4px!important;cursor:pointer}
input[type=range]{padding:0!important;accent-color:var(--acc)}

.card{
  background:var(--panel);border:1px solid var(--line);border-radius:18px;
  padding:18px;margin:8px 0 14px;box-shadow:0 8px 24px rgba(0,0,0,.25);
}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.row>.card{min-width:160px;align-self:stretch}
label{font-size:12px;color:var(--mute)}
h1{font-size:28px;margin:4px 0 14px}
h4{color:var(--acc);font-size:11px;letter-spacing:2px;margin:6px 0}
#key{display:block;margin-top:8px;width:100%;padding:14px;font:700 20px Poppins,sans-serif;border-style:dashed;border-radius:14px}
.track{height:8px;background:var(--line);border-radius:20px;margin-top:6px;overflow:hidden}
.track i{display:block;height:100%;background:var(--acc);border-radius:20px}
.chart{display:flex;gap:5px;height:120px;margin-top:12px}
.chart div{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center}
.chart i{width:70%;min-height:4px;background:linear-gradient(var(--acc), color-mix(in srgb, var(--acc) 65%, #fff));border-radius:4px}
::-webkit-scrollbar{width:6px}::-webkit-scrollbar-thumb{background:var(--line);border-radius:20px}
#toast{
  position:fixed;right:20px;bottom:20px;background:var(--good);color:#04231a;
  font-weight:700;padding:10px 18px;border-radius:999px;opacity:0;transform:translateY(16px);
  transition:.3s;pointer-events:none;z-index:50;
}
#toast.show{opacity:1;transform:none}
#bg{position:fixed;inset:0;z-index:0;background-size:cover;background-position:center;pointer-events:none}
.enter>*{animation:up .28s both}

/* ===== ZWIJANE SEKCJE W USTAWIENIACH (AKORDEONY Z ANIMACJĄ) ===== */
.acc-card{
  background:var(--panel);
  border:1px solid var(--line);
  border-radius:18px;
  margin:10px 0 14px;
  box-shadow:0 8px 24px rgba(0,0,0,.22);
  overflow:hidden;
  transition:border-color .25s ease, box-shadow .25s ease, transform .2s ease;
}
.acc-card:hover{
  border-color:color-mix(in srgb, var(--acc) 45%, var(--line));
}
.acc-card.open{
  border-color:color-mix(in srgb, var(--acc) 55%, var(--line));
  box-shadow:0 12px 32px rgba(0,0,0,.32), 0 0 0 1px color-mix(in srgb, var(--acc) 14%, transparent);
}
.acc-head{
  display:flex;align-items:center;gap:14px;
  padding:16px 20px;
  cursor:pointer;user-select:none;
  transition:background .2s ease;
}
.acc-head:hover{
  background:color-mix(in srgb, var(--acc) 6%, transparent);
}
.acc-ico{
  width:38px;height:38px;border-radius:12px;flex-shrink:0;
  display:grid;place-items:center;
  background:color-mix(in srgb, var(--acc) 16%, var(--bg));
  border:1px solid color-mix(in srgb, var(--acc) 35%, transparent);
  color:var(--acc);
  transition:background .25s ease, color .25s ease, transform .25s cubic-bezier(.2,1.3,.4,1);
}
.acc-card.open .acc-ico{
  background:var(--acc);
  color:#fff;
  transform:scale(1.05);
  box-shadow:0 4px 16px color-mix(in srgb, var(--acc) 40%, transparent);
}
.acc-title{
  flex:1;min-width:0;
}
.acc-title b{
  display:block;font-size:15px;font-weight:600;color:var(--text);
}
.acc-title small{
  display:block;font-size:12px;color:var(--mute);margin-top:2px;
}
.acc-chev{
  width:28px;height:28px;border-radius:999px;flex-shrink:0;
  display:grid;place-items:center;
  color:var(--mute);
  background:color-mix(in srgb, var(--bg) 55%, transparent);
  border:1px solid var(--line);
  transition:transform .34s cubic-bezier(.22,1,.36,1), color .2s ease, border-color .2s ease;
}
.acc-card.open .acc-chev{
  transform:rotate(180deg);
  color:var(--acc);
  border-color:color-mix(in srgb, var(--acc) 45%, transparent);
}
.acc-body{
  display:grid;
  grid-template-rows:0fr;
  transition:grid-template-rows .36s cubic-bezier(.22,1,.36,1);
}
.acc-card.open .acc-body{
  grid-template-rows:1fr;
}
.acc-inner{
  overflow:hidden;
}
.acc-pad{
  padding:4px 20px 20px;
  border-top:1px solid color-mix(in srgb, var(--line) 70%, transparent);
  opacity:0;
  transform:translateY(-6px);
  transition:opacity .28s ease .06s, transform .32s cubic-bezier(.22,1,.36,1) .04s;
}
.acc-card.open .acc-pad{
  opacity:1;
  transform:translateY(0);
}
.sub-sep{
  margin:18px 0 10px;
  padding-top:14px;
  border-top:1px dashed var(--line);
  color:var(--acc);
  font-size:11px;
  font-weight:700;
  letter-spacing:1.8px;
  text-transform:uppercase;
}

/* edytor nakładek */
#pv{
  position:relative;width:100%;border-radius:14px;border:1px solid var(--line);
  background:
    radial-gradient(circle at 20% 20%, rgba(255,255,255,.04) 1px, transparent 1px),
    linear-gradient(135deg,#181f30,#0b0e17);
  background-size:20px 20px, 100% 100%;
  overflow:hidden;touch-action:none;
}
.pvi{position:absolute;cursor:grab;touch-action:none;user-select:none}
.pvi:hover .pvbox{outline:1px solid rgba(255,255,255,.45)}
.pvi.drag{cursor:grabbing;z-index:10}
.pvi.drag .pvbox{outline:2px dashed var(--acc);outline-offset:2px}
.pvbox{
  position:relative;display:flex;align-items:center;justify-content:center;gap:8px;padding:0 14px;
  box-sizing:border-box;overflow:hidden;color:#f1eef8;font:600 13px Poppins,'Segoe UI',sans-serif;transform-origin:0 0;
}
.pvbox>*:not(.pvfill){position:relative;z-index:1}
.pvbox small{font-weight:500;font-size:11px;color:#b5afc8}
.pvnum{min-width:34px;height:34px;padding:0 8px;border-radius:17px;display:grid;place-items:center;color:#fff;font-size:17px;font-weight:700}
.pvfill{position:absolute;left:0;top:0;bottom:0;z-index:0}
.w-row{
  display:flex;align-items:center;justify-content:space-between;gap:12px;
  padding:10px 12px;border-radius:12px;background:color-mix(in srgb, var(--bg) 65%, var(--panel-solid));
  border:1px solid var(--line);margin-bottom:8px;flex-wrap:wrap;
}
.wgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px;margin-top:12px}
.wcard{background:var(--panel);border:1px solid transparent;border-radius:14px;padding:10px;cursor:pointer;transition:.15s;display:flex;flex-direction:column;gap:6px;min-width:0}
.wcard:hover{border-color:var(--acc);transform:translateY(-2px)}
.wcard b{font-size:12.5px;line-height:1.3}
.wcard small,.wv small{color:var(--mute);font-size:11px}
.wimg{aspect-ratio:1;border-radius:10px;background:color-mix(in srgb,var(--bg) 70%,var(--panel));display:flex;align-items:center;justify-content:center;overflow:hidden}
.wimg img{width:100%;height:100%;object-fit:contain}
.wchip{padding:6px 12px;border-radius:999px;font-size:12.5px}
.wchip small{opacity:.7;margin-left:4px}
.wchip.sel{background:var(--acc);border-color:var(--acc);color:#fff}
.wmodal{position:fixed;inset:0;background:rgba(0,0,0,.68);z-index:60;display:flex;align-items:center;justify-content:center;padding:24px}
.wbox{background:var(--panel-solid);border:1px solid color-mix(in srgb,var(--acc) 30%,transparent);border-radius:18px;padding:18px;max-width:780px;width:100%;max-height:86vh;overflow:auto}
.wvars{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px}
.wv{display:flex;flex-direction:column;gap:4px}

/* ===== CZAT ASYSTENTA AI ===== */
.ai-wrap{display:flex;flex-direction:column;height:calc(100vh - 110px);gap:12px}
.ai-feed{
  flex:1;overflow-y:auto;padding:14px;border-radius:18px;
  background:color-mix(in srgb, var(--bg) 70%, var(--panel-solid));
  border:1px solid var(--line);display:flex;flex-direction:column;gap:12px;
}
.msg{max-width:85%;padding:12px 16px;border-radius:16px;line-height:1.5;white-space:pre-wrap;font-size:13.5px}
.msg.user{
  align-self:flex-end;background:linear-gradient(135deg, var(--acc), color-mix(in srgb, var(--acc) 70%, #fff));
  color:#fff;font-weight:500;border-bottom-right-radius:4px;
}
.msg.bot{
  align-self:flex-start;background:var(--panel);border:1px solid var(--line);
  border-bottom-left-radius:4px;
}
.msg.err{border-color:var(--bad);color:var(--bad)}
.msg-cmds{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;padding-top:8px;border-top:1px dashed var(--line)}
.cmd-pill{
  display:inline-flex;align-items:center;gap:8px;padding:5px 10px;border-radius:999px;
  background:color-mix(in srgb, var(--acc) 14%, var(--bg));border:1px solid var(--acc);
}
.cmd-pill code{font-family:Consolas,monospace;font-size:12.5px;color:#fff}
.ai-bar{display:flex;gap:10px;align-items:center}

/* ===== ULEPSZENIA WIZUALNE UI I PALET KOLORÓW ===== */
body::before{
  content:'';position:fixed;inset:0;pointer-events:none;z-index:1;
  background:
    radial-gradient(650px circle at 12% 8%, color-mix(in srgb, var(--acc) 10%, transparent), transparent 65%),
    radial-gradient(520px circle at 92% 90%, color-mix(in srgb, var(--acc) 8%, transparent), transparent 65%);
}
#app{position:relative;z-index:2}
#top{
  backdrop-filter:blur(14px);
  box-shadow:0 4px 24px rgba(0,0,0,.28);
}
#top .title{
  background:linear-gradient(90deg, var(--text), color-mix(in srgb, var(--acc) 45%, var(--text)));
  -webkit-background-clip:text;-webkit-text-fill-color:transparent;
}
.nav-mini{
  font-weight:500;letter-spacing:.2px;
}
.nav-mini.sel{
  box-shadow:0 4px 14px color-mix(in srgb, var(--acc) 42%, transparent);
}
aside{
  backdrop-filter:blur(12px);
}
.item{
  border:1px solid color-mix(in srgb, var(--line) 55%, transparent);
  transition:transform .18s cubic-bezier(.2,1.3,.4,1), border-color .2s, background .2s, box-shadow .2s;
}
.item:hover{
  transform:translateX(4px);
  border-color:color-mix(in srgb, var(--acc) 45%, var(--line));
  box-shadow:0 6px 18px rgba(0,0,0,.22);
}
.item.sel{
  box-shadow:0 6px 20px color-mix(in srgb, var(--acc) 20%, transparent);
}
.card{
  backdrop-filter:blur(12px);
  border:1px solid color-mix(in srgb, var(--acc) 14%, var(--line));
  transition:border-color .2s, box-shadow .2s;
}
.card:hover{
  border-color:color-mix(in srgb, var(--acc) 32%, var(--line));
}
button,.btn{
  font-weight:500;
  transition:border-color .2s, background .2s, transform .15s, box-shadow .2s;
}
button:active,.btn:active{transform:scale(.97)}
.pink{
  box-shadow:0 4px 16px color-mix(in srgb, var(--acc) 32%, transparent);
}
/* Kafelki gotowych motywów (swatches) */
.swatch-grid{
  display:grid;
  grid-template-columns:repeat(auto-fill, minmax(128px, 1fr));
  gap:8px;
  margin:8px 0 14px;
}
.swatch{
  display:flex;align-items:center;gap:9px;
  padding:8px 12px;border-radius:12px;
  border:1px solid var(--line);
  cursor:pointer;text-align:left;
  font-size:12.5px;font-weight:600;color:#f4f2fa;
  transition:transform .16s cubic-bezier(.2,1.4,.4,1), border-color .2s, box-shadow .2s;
  position:relative;overflow:hidden;
}
.swatch:hover{
  transform:translateY(-2px);
  box-shadow:0 8px 20px rgba(0,0,0,.35);
}
.swatch.active{
  border-width:1.5px;
  box-shadow:0 0 0 2px color-mix(in srgb, var(--acc) 28%, transparent), 0 8px 20px rgba(0,0,0,.35);
}
.swatch-dot{
  width:14px;height:14px;border-radius:50%;flex-shrink:0;
  box-shadow:0 0 10px currentColor;
}
.color-pick-card{
  display:flex;align-items:center;gap:12px;
  padding:10px 14px;border-radius:14px;
  background:color-mix(in srgb, var(--bg) 60%, var(--panel-solid));
  border:1px solid var(--line);
  flex:1;min-width:145px;
}
.color-pick-card input[type=color]{
  width:42px!important;height:36px;border-radius:10px;border:1px solid rgba(255,255,255,.15);
  background:transparent;padding:2px!important;
}
.color-pick-card div b{display:block;font-size:12.5px;color:var(--text)}
.color-pick-card div small{font-size:11px;color:var(--mute);font-family:monospace}

/*NOXFX*/
body::before{inset:-20%;animation:aurora 14s ease-in-out infinite alternate;
  background:
    radial-gradient(600px circle at 20% 20%,color-mix(in srgb,var(--acc) 20%,transparent),transparent 65%),
    radial-gradient(520px circle at 80% 75%,color-mix(in srgb,var(--acc) 12%,#7b4dff 10%),transparent 65%),
    radial-gradient(400px circle at 70% 15%,color-mix(in srgb,#ffc857 8%,transparent),transparent 65%)}
@keyframes aurora{to{transform:translate(5%,-4%) scale(1.08)}}
.card,.acc-card{
  background:linear-gradient(160deg,color-mix(in srgb,#fff 6%,var(--panel)),var(--panel) 45%);
  border-color:color-mix(in srgb,var(--acc) 22%,transparent);
  box-shadow:0 16px 40px rgba(0,0,0,.38),inset 0 1px 0 rgba(255,255,255,.08)}
.card:hover,.acc-card:hover{box-shadow:0 18px 46px rgba(0,0,0,.42),0 0 28px color-mix(in srgb,var(--acc) 18%,transparent),inset 0 1px 0 rgba(255,255,255,.1)}
main h1{font-weight:700;width:fit-content;
  background:linear-gradient(100deg,var(--text) 30%,var(--acc) 50%,var(--text) 70%) 0 0/250% 100%;
  -webkit-background-clip:text;-webkit-text-fill-color:transparent;animation:flow 6s linear infinite}
@keyframes flow{to{background-position:-250% 0}}
button,.btn{position:relative;overflow:hidden}
button::after,.btn::after{content:'';position:absolute;top:0;bottom:0;left:-60%;width:40%;pointer-events:none;
  background:linear-gradient(100deg,transparent,rgba(255,255,255,.22),transparent);transform:skewX(-20deg);transition:left .5s}
button:hover::after,.btn:hover::after{left:130%}
.item.sel{background:linear-gradient(90deg,color-mix(in srgb,var(--acc) 28%,var(--panel)),var(--panel));box-shadow:inset 3px 0 0 var(--acc),0 8px 24px color-mix(in srgb,var(--acc) 22%,transparent)}
.node{background:linear-gradient(150deg,color-mix(in srgb,#fff 8%,var(--panel-solid)),var(--panel-solid));box-shadow:0 10px 30px rgba(0,0,0,.4),inset 0 1px 0 rgba(255,255,255,.1)}
.node .ico{background:linear-gradient(135deg,var(--acc),color-mix(in srgb,var(--acc) 50%,#7b4dff))}
#center,#splash .name{font-family:'Cinzel Decorative',serif}
#center::before{content:'';position:absolute;left:14px;top:-25px;width:52px;height:36px;transform:rotate(-18deg);
  filter:drop-shadow(0 0 8px #ffc857);
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 50 34'%3E%3Cpath d='M7 32L2 8 16 19 25 2 34 19 48 8 43 32Z' fill='%23f4bd3c' stroke='%23fff4bd' stroke-width='1.5'/%3E%3C/svg%3E") center/contain no-repeat}
::-webkit-scrollbar-thumb{background:linear-gradient(var(--acc),color-mix(in srgb,var(--acc) 40%,#7b4dff))}
@media (prefers-reduced-motion:reduce){body::before,main h1{animation:none}}

/*NOXFX2*/
:root{--acc2:color-mix(in srgb,var(--acc) 55%,#8b5cf6)}
#app::before{content:'';position:fixed;inset:0;pointer-events:none;opacity:.5;
  background-image:radial-gradient(1px 1px at 20px 30px,#fff6,transparent),radial-gradient(1px 1px at 90px 120px,#fff4,transparent),radial-gradient(1.5px 1.5px at 160px 70px,color-mix(in srgb,var(--acc) 80%,transparent),transparent);
  background-size:210px 190px}
#top::after{content:'';position:absolute;left:0;right:0;bottom:-1px;height:2px;
  background:linear-gradient(90deg,transparent,var(--acc),var(--acc2),transparent)}
#top{position:relative}
.pink,.nav-mini.sel,.wchip.sel{background:linear-gradient(120deg,var(--acc),var(--acc2));border-color:transparent;text-shadow:0 1px 2px #0006}
h4,.sub-sep{letter-spacing:2.5px;text-shadow:0 0 14px color-mix(in srgb,var(--acc) 60%,transparent)}
input[type=checkbox]:checked{background:linear-gradient(90deg,var(--acc2),var(--acc));box-shadow:0 0 14px color-mix(in srgb,var(--acc) 55%,transparent)}
input[type=range]{appearance:none;height:6px;border-radius:9px;background:linear-gradient(90deg,var(--acc2),var(--acc))}
input[type=range]::-webkit-slider-thumb{appearance:none;width:17px;height:17px;border-radius:50%;background:#fff;border:3px solid var(--acc);box-shadow:0 0 12px var(--acc);cursor:pointer}
.chart i{background:linear-gradient(var(--acc),var(--acc2));box-shadow:0 0 12px color-mix(in srgb,var(--acc) 45%,transparent);border-radius:6px 6px 2px 2px}
.track i{background:linear-gradient(90deg,var(--acc2),var(--acc));box-shadow:0 0 10px var(--acc)}
.card,.item,.wcard,.w-row{transition:transform .2s,border-color .2s,box-shadow .2s}
.wcard:hover,.w-row:hover{transform:translateY(-2px);box-shadow:0 10px 26px color-mix(in srgb,var(--acc) 22%,transparent)}
.item .ico2,.acc-card.open .acc-ico{background:linear-gradient(135deg,var(--acc),var(--acc2))}
.swatch{border-radius:16px;padding:12px}
::selection{background:var(--acc);color:#fff}
</style>
<link href="https://fonts.googleapis.com/css2?family=Cinzel+Decorative:wght@700&display=swap" rel="stylesheet">

<div id="splash">
  <svg width="150" height="150" viewBox="0 0 150 150" fill="none">
    <circle class="ring" cx="75" cy="75" r="68" stroke="var(--acc)" stroke-width="3" stroke-linecap="round"/>
    <path class="hex" d="M75 24 119 50v50L75 126 31 100V50z" stroke="var(--acc)" stroke-width="4" stroke-linejoin="round"/>
    <path class="bolt" d="M82 45 55 80h17l-6 28 30-39H78z" fill="var(--acc)"/>
  </svg>
  <div class="name">BINDER<span>.</span></div>
  <div class="load"><i></i></div>
</div>
<div id="bg"></div>

<!-- DRZEWKO HOME -->
<div id="home">
  <div id="hint">Przeciągaj węzły · przeciągaj tło = przesuwanie planszy · kółko = zoom · podwójne kliknięcie = reset widoku</div>
  <div id="viewport">
    <div id="tree">
      <svg id="lines" viewBox="0 0 1600 1100" preserveAspectRatio="xMidYMid meet"></svg>
      <div id="center" data-id="root">BINDER<span>.</span></div>
    </div>
  </div>
  <div id="status-pill">
    <span id="bind-state">Bindy: …</span>
    <button onclick="toggleBinds()">F6 Toggle</button>
    <button onclick="resetTreeLayout()">Reset układu</button>
    <button id="upd-pill" class="pink" style="display:none" onclick="openUpdates()">Dostępna aktualizacja</button>
  </div>
</div>

<!-- APP (sekcje) -->
<div id="app">
  <div id="top">
    <button class="back" onclick="goHome()">← Drzewko</button>
    <div class="title" id="top-title">Sekcja</div>
    <div class="spacer"></div>
    <div id="nav-mini"></div>
  </div>
  <aside id="side">
    <h4 id="head"></h4>
    <button class="pink" onclick="add()">+ Dodaj</button>
    <label class="btn" id="imp">Importuj txt<input type="file" accept=".txt" hidden onchange="imp(this)"></label>
    <button class="btn" id="exp" onclick="exportBinds()">Eksportuj</button>
    <button class="btn" id="wearbtn" onclick="go('wear')" style="display:none">Ubrania rządowe →</button>
    <button class="btn pink" id="aibtn" onclick="go('ai')" style="display:none">Asystent AI →</button>
    <input id="q" placeholder="Szukaj…" oninput="list()">
    <div id="list"></div>
  </aside>
  <main id="main"></main>
</div>
<div id="toast">✓ Zapisano</div>

<script>
const TREE_W = 1600, TREE_H = 1100;
const DEFAULT_LAYOUT = {
  root: {x: 800, y: 920},
  bindy: {x: 320, y: 560},
  praca: {x: 800, y: 500},
  system: {x: 1280, y: 560},
  text: {x: 180, y: 280},
  inst: {x: 420, y: 220},
  stats: {x: 640, y: 230},
  kb: {x: 920, y: 250},
  ai: {x: 820, y: 90},
  wear: {x: 1050, y: 90},
  admin: {x: 1180, y: 260},
  set: {x: 1420, y: 320},
};
const BRANCHES = [
  {id:'bindy', label:'Bindy', children:[
    {id:'text', label:'Bindy pisane', sub:'skróty + spacja', icon:'bolt'},
    {id:'inst', label:'Bindy Instant', sub:'numpad / F / mysz', icon:'zap'},
  ]},
  {id:'praca', label:'Praca', children:[
    {id:'stats', label:'Statystyki', sub:'raporty i cele', icon:'chart'},
    {id:'kb', label:'Baza wiedzy', sub:'notatki dla AI', icon:'book'},
    {id:'ai', label:'Asystent AI', sub:'regulamin i kary', icon:'spark', from:'kb'},
    {id:'wear', label:'Ubrania rządowe', sub:'dozwolone w agencjach', icon:'shirt', from:'kb'},
  ]},
  {id:'system', label:'System', children:[
    {id:'admin', label:'Admin Panel', sub:'wsparcie', icon:'shield'},
    {id:'set', label:'Ustawienia', sub:'motyw, AI i HUD', icon:'gear'},
  ]},
];
const PAGES = BRANCHES.flatMap(b => b.children.map(c => ({...c, branch:b.id})));

const ICONS = {
  bolt: '<path d="M13 2 4 14h6l-1 8 10-13h-6z"/>',
  zap:  '<path d="M6 2h12l-4 7h5L8 22l2-9H6z"/>',
  chart:'<path d="M4 12h4v8H4zM10 4h4v16h-4zM16 9h4v11h-4z"/>',
  spark:'<path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/>',
  shirt:'<path d="M8 3 3 6l2 4 3-1v12h8V9l3 1 2-4-5-3a4 4 0 0 1-8 0z"/>',
  book: '<path d="M3 4h8v16H3zM13 4h8v16h-8z"/>',
  shield:'<path d="M12 2 4 5v6c0 5 3.5 9 8 11 4.5-2 8-6 8-11V5z"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4" stroke="currentColor" fill="none" stroke-width="2"/>',
  hud:  '<rect x="3" y="4" width="18" height="14" rx="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M7 9h6M7 13h4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  palette:'<path d="M12 3a9 9 0 0 0 0 18 1.5 1.5 0 0 0 1.5-1.5c0-.4-.15-.75-.4-1.02-.24-.26-.38-.6-.38-.98a1.5 1.5 0 0 1 1.5-1.5H16a5 5 0 0 0 5-5c0-4.42-4.03-8-9-8z"/>',
  chev: '<path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
};

let T, per = 1, S, page = 'home', cur = 0, timer, BG = '';
let layout = {...DEFAULT_LAYOUT};
let cam = {x: 0, y: 0, scale: 1};
let drag = null;
let pathEls = {};
let openAcc = {act: false, ai: false, hud: false, admin: false, uid: false, theme: false, upd: false};
let aiChat = [];

const $ = id => document.getElementById(id);
const esc = s => String(s||'').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const arr = p => ({text:S.binds, inst:S.instant, kb:S.kb, stats:S.counters}[p || page]);
const name = b => page=='stats' ? b.name : page=='text' ? b.p+b.c : page=='inst' ? b.k : b.title || 'Bez tytułu';
const sub = b => {
  if(page=='stats') return `${log(b).length} łącznie, dziś ${count(b,0,0)}`;
  if(page=='kb') return b.text;
  const first = (b.t&&b.t[0])||'';
  return (b.seq && b.t && b.t.length > 1) ? `[${b.t.length} kroki] ${first}` : first;
};

function svgIcon(name){
  return `<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">${ICONS[name]||''}</svg>`;
}

function softCurve(x1,y1,x2,y2){
  const dx = x2 - x1, dy = y2 - y1;
  const dist = Math.hypot(dx, dy) || 1;
  const bend = Math.min(120, dist * 0.35);
  const c1x = x1 + dx * 0.15;
  const c1y = y1 - bend * (dy < 0 ? 1 : 0.4);
  const c2x = x2 - dx * 0.15;
  const c2y = y2 + bend * (dy < 0 ? 0.35 : 0.15);
  return `M ${x1} ${y1} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${x2} ${y2}`;
}

function applyCam(){
  const vp = $('viewport');
  if(!vp) return;
  vp.style.transform = `translate(${cam.x}px, ${cam.y}px) scale(${cam.scale})`;
}

function centerCam(){
  const home = $('home');
  if(!home) return;
  const r = home.getBoundingClientRect();
  cam.scale = Math.min(1, Math.min(r.width / TREE_W, r.height / TREE_H) * 0.92);
  cam.x = (r.width - TREE_W * cam.scale) / 2;
  cam.y = (r.height - TREE_H * cam.scale) / 2;
  applyCam();
}

function posOf(id){
  return layout[id] || DEFAULT_LAYOUT[id] || {x:800,y:500};
}

function redrawLinks(){
  const root = posOf('root');
  const fork = {x: root.x, y: root.y - 140};
  if(pathEls.trunk){
    pathEls.trunk.setAttribute('d', softCurve(root.x, root.y, fork.x, fork.y));
  }
  BRANCHES.forEach(br => {
    const j = posOf(br.id);
    if(pathEls['to_'+br.id]){
      pathEls['to_'+br.id].setAttribute('d', softCurve(fork.x, fork.y, j.x, j.y));
    }
    br.children.forEach(ch => {
      const p = posOf(ch.id);
      const s0 = ch.from ? posOf(ch.from) : j;
      if(pathEls['leaf_'+ch.id]){
        pathEls['leaf_'+ch.id].setAttribute('d', softCurve(s0.x, s0.y, p.x, p.y));
      }
    });
  });
}

function placeEl(el, id){
  const p = posOf(id);
  el.style.left = p.x + 'px';
  el.style.top = p.y + 'px';
}

function persistLayout(){
  if(!S) return;
  S.treeLayout = {...layout};
  try{ pywebview.api.save(S); }catch(e){}
}

function resetTreeLayout(){
  layout = {...DEFAULT_LAYOUT};
  persistLayout();
  buildTree(false);
  centerCam();
}

function settlePath(pth){
  pth.addEventListener('animationend', () => {
    pth.style.animation = 'none';
    pth.style.strokeDasharray = 'none';
    pth.style.strokeDashoffset = '0';
  });
}

function buildTree(animate=true){
  const tree = $('tree');
  tree.querySelectorAll('.node,.junction,.branch-label').forEach(e => e.remove());
  const svg = $('lines');
  svg.setAttribute('viewBox', `0 0 ${TREE_W} ${TREE_H}`);
  svg.innerHTML = '';
  pathEls = {};

  if(S && S.treeLayout){
    layout = {...DEFAULT_LAYOUT, ...S.treeLayout};
  }
  if(layout.wear && layout.wear.x === 810 && layout.wear.y === 80) layout.wear = {...DEFAULT_LAYOUT.wear};

  const root = posOf('root');
  const fork = {x: root.x, y: root.y - 140};

  const trunk = document.createElementNS('http://www.w3.org/2000/svg','path');
  trunk.setAttribute('class','trunk');
  trunk.setAttribute('d', softCurve(root.x, root.y, fork.x, fork.y));
  if(animate) trunk.style.animationDelay = '0.05s';
  else { trunk.style.strokeDashoffset = '0'; trunk.style.animation = 'none'; trunk.style.strokeDasharray = 'none'; }
  settlePath(trunk);
  svg.appendChild(trunk);
  pathEls.trunk = trunk;

  const center = $('center');
  placeEl(center, 'root');
  center.onpointerdown = (e) => startDrag(e, 'root', center);
  if(!center.dataset.rdy){
    center.dataset.rdy = '1';
    center.addEventListener('animationend', (e) => { if(e.animationName === 'rootIn') center.classList.add('ready'); });
  }

  BRANCHES.forEach((br, bi) => {
    const delayB = 0.12 + bi * 0.1;
    const j = posOf(br.id);

    const toJ = document.createElementNS('http://www.w3.org/2000/svg','path');
    toJ.setAttribute('d', softCurve(fork.x, fork.y, j.x, j.y));
    if(animate) toJ.style.animationDelay = delayB + 's';
    else { toJ.style.strokeDashoffset='0'; toJ.style.animation='none'; toJ.style.strokeDasharray='none'; }
    settlePath(toJ);
    svg.appendChild(toJ);
    pathEls['to_'+br.id] = toJ;

    const jun = document.createElement('div');
    jun.className = 'junction';
    jun.dataset.id = br.id;
    placeEl(jun, br.id);
    if(animate) jun.style.animationDelay = (delayB+0.2)+'s, '+(delayB+0.55)+'s';
    else { jun.style.opacity=1; jun.style.animation='none'; }
    jun.onpointerdown = (e) => startDrag(e, br.id, jun);
    jun.addEventListener('animationend', (e) => { if(e.animationName === 'dotIn') jun.classList.add('ready'); });
    tree.appendChild(jun);

    const lab = document.createElement('div');
    lab.className = 'branch-label';
    lab.dataset.for = br.id;
    lab.textContent = br.label;
    placeEl(lab, br.id);
    if(animate) lab.style.animationDelay = (delayB+0.25)+'s';
    else { lab.style.opacity=1; lab.style.animation='none'; }
    tree.appendChild(lab);

    br.children.forEach((ch, ci) => {
      const delay = delayB + 0.18 + ci * 0.08;
      const p = posOf(ch.id);
      const s0 = ch.from ? posOf(ch.from) : j;

      const path = document.createElementNS('http://www.w3.org/2000/svg','path');
      path.setAttribute('d', softCurve(s0.x, s0.y, p.x, p.y));
      if(animate) path.style.animationDelay = delay + 's';
      else { path.style.strokeDashoffset='0'; path.style.animation='none'; path.style.strokeDasharray='none'; }
      settlePath(path);
      svg.appendChild(path);
      pathEls['leaf_'+ch.id] = path;

      const el = document.createElement('div');
      el.className = 'node';
      el.dataset.id = ch.id;
      placeEl(el, ch.id);
      if(animate) el.style.animationDelay = delay + 's';
      else { el.style.opacity=1; el.style.animation='none'; }
      el.innerHTML = `<div class="ico">${svgIcon(ch.icon)}</div><div><b>${ch.label}</b><small>${ch.sub}</small></div>`;
      el.onpointerdown = (e) => startDrag(e, ch.id, el);
      el.addEventListener('animationend', (e) => { if(e.animationName === 'nodeIn') el.classList.add('ready'); });
      el.ondblclick = (e) => { e.stopPropagation(); go(ch.id); };
      el.addEventListener('pointerup', (e) => {
        if(drag && drag.id === ch.id && !drag.moved) go(ch.id);
      });
      tree.appendChild(el);
    });
  });
}

let gl = null;

function dragScaleOf(el){
  if(el.classList.contains('junction')) return 1.6;
  if(el.id === 'center') return 1.04;
  return 1.07;
}

function glideStep(){
  const g = gl;
  if(!g) return;
  const k = g.released ? 0.2 : 0.34;
  const nx = g.cx + (g.tx - g.cx) * k;
  const ny = g.cy + (g.ty - g.cy) * k;
  const vx = nx - g.cx;
  g.cx = nx; g.cy = ny;
  layout[g.id] = {x: nx, y: ny};
  placeEl(g.el, g.id);
  if(g.lab) placeEl(g.lab, g.id);
  redrawLinks();
  if(!g.released){
    g.tilt += (Math.max(-8, Math.min(8, vx * 0.7)) - g.tilt) * 0.22;
    g.el.style.transform = `translate(-50%,-50%) scale(${g.sc}) rotate(${g.tilt.toFixed(2)}deg)`;
  }
  if(g.released && Math.abs(g.tx - g.cx) < 0.3 && Math.abs(g.ty - g.cy) < 0.3){
    layout[g.id] = {x: g.tx, y: g.ty};
    placeEl(g.el, g.id);
    if(g.lab) placeEl(g.lab, g.id);
    redrawLinks();
    gl = null;
    if(g.moved) persistLayout();
    return;
  }
  g.raf = requestAnimationFrame(glideStep);
}

function finishGlide(){
  if(!gl) return;
  cancelAnimationFrame(gl.raf);
  const g = gl;
  gl = null;
  layout[g.id] = {x: g.tx, y: g.ty};
  placeEl(g.el, g.id);
  if(g.lab) placeEl(g.lab, g.id);
  g.el.style.transform = '';
  redrawLinks();
  if(g.moved) persistLayout();
}

function startDrag(e, id, el){
  if(e.button !== 0) return;
  e.stopPropagation();
  e.preventDefault();
  el.setPointerCapture?.(e.pointerId);
  finishGlide();
  el.classList.add('ready');
  const p = posOf(id);
  drag = {
    type: 'node', id, el,
    startX: e.clientX, startY: e.clientY,
    origX: p.x, origY: p.y,
    moved: false,
  };
  gl = {
    id, el, lab: document.querySelector(`.branch-label[data-for="${id}"]`),
    cx: p.x, cy: p.y, tx: p.x, ty: p.y,
    tilt: 0, sc: dragScaleOf(el), released: false, moved: false, raf: 0,
  };
  el.classList.add('dragging');
  el.style.transform = `translate(-50%,-50%) scale(${gl.sc})`;
  $('home').classList.add('dragging-node');
  gl.raf = requestAnimationFrame(glideStep);
}

function onPointerMove(e){
  if(!drag) return;
  if(drag.type === 'pan'){
    cam.x = drag.origX + (e.clientX - drag.startX);
    cam.y = drag.origY + (e.clientY - drag.startY);
    applyCam();
    return;
  }
  if(drag.type === 'node'){
    const dx = (e.clientX - drag.startX) / cam.scale;
    const dy = (e.clientY - drag.startY) / cam.scale;
    if(Math.abs(dx)+Math.abs(dy) > 4) drag.moved = true;
    if(drag.moved && gl){
      gl.moved = true;
      gl.tx = Math.max(40, Math.min(TREE_W - 40, drag.origX + dx));
      gl.ty = Math.max(40, Math.min(TREE_H - 40, drag.origY + dy));
    }
  }
}

function onPointerUp(e){
  if(!drag) return;
  if(drag.type === 'node'){
    drag.el.classList.remove('dragging');
    $('home').classList.remove('dragging-node');
    if(gl){
      gl.released = true;
      gl.el.style.transform = '';
    }
  }
  if(drag.type === 'pan'){
    $('home').classList.remove('panning');
  }
  drag = null;
}

function initTreeInteractions(){
  const home = $('home');
  home.addEventListener('pointerdown', (e) => {
    if(e.button !== 0) return;
    if(e.target.closest('.node, .junction, #center, button')) return;
    drag = {
      type: 'pan',
      startX: e.clientX, startY: e.clientY,
      origX: cam.x, origY: cam.y,
    };
    home.classList.add('panning');
  });
  window.addEventListener('pointermove', onPointerMove);
  window.addEventListener('pointerup', onPointerUp);
  home.addEventListener('wheel', (e) => {
    e.preventDefault();
    const prev = cam.scale;
    const next = Math.min(1.8, Math.max(0.35, cam.scale * (e.deltaY < 0 ? 1.08 : 0.92)));
    const rect = home.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    cam.x = mx - (mx - cam.x) * (next / prev);
    cam.y = my - (my - cam.y) * (next / prev);
    cam.scale = next;
    applyCam();
  }, {passive:false});
  home.addEventListener('dblclick', (e) => {
    if(e.target.closest('.node, .junction, #center, button')) return;
    centerCam();
  });
}

function updateStatus(){
  const el = $('bind-state');
  if(!el||!S) return;
  el.innerHTML = S.on
    ? 'Bindy: <span class="on">ON</span>'
    : 'Bindy: <span class="off">OFF</span>';
}

async function toggleBinds(){
  S.on = !S.on;
  await save();
  updateStatus();
}

/* ===== MODULARNY EDYTOR NAKŁADEK ===== */
let SCR = {vx:0, vy:0, w:1920, h:1080}, pvDrag = null, liveT = 0, livePending = null;
let screenEditActive = false;

const WIDGET_META = [
  {key:'w_today',  label:'Reporty + cel',     w:350, h:46},
  {key:'w_time',   label:'Czas pracy',        w:122, h:46},
  {key:'w_ai',     label:'Asystent AI (przycisk w grze)', w:156, h:46},
  {key:'w_left',   label:'Pozostało do celu', w:235, h:44},
  {key:'w_prog',   label:'Pasek postępu',     w:265, h:42},
  {key:'w_status', label:'Status bindów',     w:142, h:42},
  {key:'w_total',  label:'Łącznie reportów',  w:154, h:42},
  {key:'w_uid',    label:'Łapacz UID',        w:290, h:98},
  {key:'notify',   label:'Powiadomienie +1',  w:340, h:68},
];

function live(patch){
  livePending = Object.assign(livePending || {}, patch);
  if(liveT) return;
  liveT = setTimeout(() => {
    const p = livePending; livePending = null; liveT = 0;
    try{ pywebview.api.hud_live(p); }catch(e){}
  }, 40);
}

function liveWidget(wkey, patch){
  S.hudcfg.widgets[wkey] = Object.assign(S.hudcfg.widgets[wkey] || {}, patch);
  live({widgets: {[wkey]: S.hudcfg.widgets[wkey]}});
  renderPreview();
}

function hc(k, v){ S.hudcfg[k] = v; live({[k]: v}); renderPreview(); }

async function toggleScreenEdit(){
  screenEditActive = !screenEditActive;
  await pywebview.api.hud_edit(screenEditActive);
  const btn = $('btn-screen-edit');
  if(btn){
    btn.textContent = screenEditActive ? '✓ Zakończ przesuwanie na ekranie' : 'Przesuwaj bezpośrednio na ekranie';
    btn.classList.toggle('pink', screenEditActive);
  }
  if(!screenEditActive){
    const fresh = await pywebview.api.widget_commit();
    S.hudcfg.widgets = fresh;
    renderPreview();
    save();
  }
}

async function resetPos(){
  const r = await pywebview.api.hud_reset_pos();
  S.hudcfg.widgets = r;
  renderPreview();
  if(page==='set') settings();
}

function renderPreview(){
  const pv = $('pv'); if(!pv || !S) return;
  pv.style.aspectRatio = SCR.w + ' / ' + SCR.h;
  const c = S.hudcfg, f = pv.clientWidth / SCR.w;
  const vx = SCR.vx || 0, vy = SCR.vy || 0;

  const mainC = (S.counters && (S.counters.find(x => x.id === 'rep') || S.counters[0])) || {id: 'rep'};
  const logs = (T && T.log && T.log[mainC.id]) || [];
  const todayDone = logs.filter(ts => ago(ts) === 0).length;
  const totalDone = logs.length;
  const goalVal = Math.max(1, S.goal || 30);
  const leftVal = Math.max(0, goalVal - todayDone);
  const pctVal = Math.min(100, Math.round((todayDone / goalVal) * 100));
  const leftWord = leftVal === 1
    ? 'został jeszcze 1 report'
    : ((leftVal % 10 >= 2 && leftVal % 10 <= 4 && (leftVal % 100 < 12 || leftVal % 100 > 14))
        ? `zostały jeszcze ${leftVal} reporty`
        : `zostało jeszcze ${leftVal} reportów`);

  pv.innerHTML = WIDGET_META.map(it => {
    const wc = (c.widgets && c.widgets[it.key]) || {on:true, x:24, y:24, scale:100};
    if(!wc.on) return '';
    const k = (wc.scale || 100) / 100;
    const x = Math.max(0, Math.min(SCR.w - it.w*k, (wc.x || 0) - vx));
    const y = Math.max(0, Math.min(SCR.h - it.h*k, (wc.y || 0) - vy));
    const isNotif = it.key === 'notify';
    const acc = isNotif ? c.nacc : c.acc;
    const bg = isNotif ? c.nbg : c.bg;
    const rad = (it.key === 'w_uid' ? 22 : it.h / 2) * (c.radius ?? 100) / 100;
    const borderCol = acc;
    const soft = `color-mix(in srgb,${acc} 50%,white)`;

    let inner = '', fill = '', justify = 'center';
    if(it.key === 'w_today'){
      inner = `<b style="color:#fff;font-size:14px">Reporty</b><b style="color:${soft};font-size:14px">${todayDone}</b><span style="color:${soft};font-size:12px;font-weight:500">${leftVal > 0 ? leftWord : 'cel osiągnięty!'}</span>`;
    } else if(it.key === 'w_ai'){
      inner = `<span style="width:24px;height:24px;border-radius:50%;background:${acc};display:grid;place-items:center;font-size:11px;font-weight:700">AI</span><b style="color:#fff;font-size:13.5px">Asystent AI</b>`;
    } else if(it.key === 'w_left'){
      inner = `<span style="color:${soft}">${leftVal > 0 ? leftWord : 'Cel zrobiony!'}</span>`;
    } else if(it.key === 'w_prog'){
      justify = 'space-between';
      fill = `<div class="pvfill" style="width:${pctVal}%;background:linear-gradient(90deg,color-mix(in srgb,${acc} 22%,transparent),color-mix(in srgb,${acc} 55%,transparent));border-right:3px solid ${acc}"></div>`;
      inner = `<small>Cel: ${todayDone}/${goalVal}</small><b>${pctVal}%</b>`;
    } else if(it.key === 'w_status'){
      inner = `<span style="width:8px;height:8px;border-radius:50%;background:${S.on?'#43d9a3':'#ff6b5e'}"></span><span>Bindy ${S.on?'ON':'OFF'}</span>`;
    } else if(it.key === 'w_uid'){
      const row = (l,v,h) => `<div style="background:rgba(255,255,255,.07);border-radius:10px;height:${h}px;display:flex;align-items:center;gap:12px;padding:0 12px"><small style="color:${acc};font-weight:700">${l}</small><b>${v}</b></div>`;
      inner = `<div style="width:100%;display:flex;flex-direction:column;gap:4px;margin:0 -4px"><small style="color:${acc};font-weight:700">● ŁAPACZ UID</small>${row('UID','139843',33)}${row('NICK','Aniela Mannelli',24)}</div>`;
    } else if(it.key === 'w_total'){
      inner = `<small>Łącznie:</small><b>${totalDone}</b>`;
    } else if(it.key === 'w_time'){
      const sec = (T && T.seconds) || 0;
      const hh = String(Math.floor(sec/3600)).padStart(2,'0');
      const mm = String(Math.floor((sec%3600)/60)).padStart(2,'0');
      const ss = String(sec%60).padStart(2,'0');
      inner = `<b style="color:#fff;font-size:15px;letter-spacing:.5px">${hh}:${mm}:${ss}</b>`;
    } else if(it.key === 'notify'){
      justify = 'flex-start';
      inner = `<div class="pvnum" style="background:${acc};min-width:46px;height:46px;border-radius:23px">+1</div><div style="line-height:1.25;overflow:hidden"><div>${esc(c.ntext||'Dostałeś report!')}</div><small>Dziś: ${todayDone} / ${goalVal}</small></div>`;
    }

    return `<div class="pvi" data-k="${it.key}" title="${it.label}" style="left:${x*f}px;top:${y*f}px;width:${it.w*k*f}px;height:${it.h*k*f}px">
      <div class="pvbox" style="width:${it.w}px;height:${it.h}px;justify-content:${justify};transform:scale(${k*f});background:linear-gradient(180deg, rgba(255,255,255,.06) 0%, rgba(255,255,255,0) 48%), linear-gradient(90deg, color-mix(in srgb,${acc} 12%, ${bg}), ${bg});box-shadow:inset 0 0 0 1.25px ${borderCol}, 0 6px 18px rgba(0,0,0,.45), 0 0 14px color-mix(in srgb,${acc} 22%, transparent);border-radius:${rad}px;opacity:${Math.max(.35, (c.opacity||235)/255)}">${fill}${inner}</div>
    </div>`;
  }).join('');

  pv.querySelectorAll('.pvi').forEach(el => el.onpointerdown = e => pvDown(e, el));
}

function pvDown(e, el){
  if(e.button !== 0) return;
  e.preventDefault();
  const it = WIDGET_META.find(i => i.key === el.dataset.k);
  const wc = S.hudcfg.widgets[it.key];
  const k = (wc.scale || 100) / 100, f = $('pv').clientWidth / SCR.w;
  const vx = SCR.vx || 0, vy = SCR.vy || 0;
  const ox = Math.max(0, Math.min(SCR.w - it.w*k, (wc.x || 0) - vx));
  const oy = Math.max(0, Math.min(SCR.h - it.h*k, (wc.y || 0) - vy));
  pvDrag = {it, el, k, f, sx:e.clientX, sy:e.clientY, ox, oy};
  el.classList.add('drag');
  el.setPointerCapture(e.pointerId);
  el.onpointermove = pvMove;
  el.onpointerup = el.onpointercancel = pvUp;
}

function pvMove(e){
  const d = pvDrag; if(!d) return;
  const w = d.it.w*d.k, h = d.it.h*d.k;
  const vx = SCR.vx || 0, vy = SCR.vy || 0;
  const x = Math.round(Math.max(0, Math.min(SCR.w - w, d.ox + (e.clientX - d.sx)/d.f)));
  const y = Math.round(Math.max(0, Math.min(SCR.h - h, d.oy + (e.clientY - d.sy)/d.f)));
  d.el.style.left = x*d.f + 'px';
  d.el.style.top = y*d.f + 'px';
  S.hudcfg.widgets[d.it.key].x = x + vx;
  S.hudcfg.widgets[d.it.key].y = y + vy;
  live({widgets: {[d.it.key]: {x: x + vx, y: y + vy}}});
}

function pvUp(){
  if(!pvDrag) return;
  pvDrag.el.classList.remove('drag');
  pvDrag = null;
  save();
}

addEventListener('resize', () => { if(page==='set') renderPreview(); });

async function goHome(){
  screenEditActive = false;
  pywebview.api.hud_edit(false);
  page = 'home';
  $('home').classList.remove('hidden');
  $('app').classList.remove('show');
  try{ pywebview.api.panel_view(false,0); }catch(e){}
  updateStatus();
  requestAnimationFrame(() => { redrawLinks(); applyCam(); });
}

async function go(p){
  if(p !== 'set'){
    screenEditActive = false;
    pywebview.api.hud_edit(false);
  }
  if(p === 'set' && page !== 'set') Object.keys(openAcc).forEach(k => openAcc[k] = false);
  page = p; cur = 0; $('q').value = '';
  $('home').classList.add('hidden');
  $('app').classList.add('show');
  T = await pywebview.api.stats();
  await showPanel(p==='admin');
  draw();
}

async function save(){
  navMini();
  if(S.uid){ const u = await pywebview.api.uid_cfg(); Object.assign(S.uid, {dx:u.dx||0, dy:u.dy||0, r:u.r||170}); }
  await pywebview.api.save(S);
  $('toast').classList.add('show');
  clearTimeout(timer);
  timer = setTimeout(() => $('toast').classList.remove('show'), 1100);
  updateStatus();
}

function navMini(){
  $('nav-mini').innerHTML = PAGES.filter(p => p.id !== 'wear').map(p =>
    `<div class="nav-mini ${(p.id===page || (p.id==='kb' && page==='wear'))?'sel':''}" onclick="go('${p.id}')">${p.label}</div>`
  ).join('');
  const curP = PAGES.find(x => x.id===page);
  $('top-title').textContent = curP ? curP.label : '';
}

function list(){
  if(['set','admin','wear','ai'].includes(page)) return;
  const q = ($('q').value||'').toLowerCase();
  const top = $('list').scrollTop;
  $('list').innerHTML = arr().map((b,i) => {
    const hay = (name(b)+' '+(page==='kb'?b.text:(b.t||[]).join(' '))).toLowerCase();
    if(!hay.includes(q)) return '';
    const seqBadge = (b.seq && b.t && b.t.length > 1) ? `<span class="badge-seq">SEQ</span>` : '';
    return `<div class="item ${i===cur?'sel':''}" onclick="cur=${i};draw()">
      <div class="ico2">${esc((name(b).replace(/^\W+/,'')[0]||'?').toUpperCase())}</div>
      <div style="min-width:0;flex:1"><b>${esc(name(b))}${seqBadge}</b><small>${esc(sub(b))}</small></div></div>`;
  }).join('');
  $('list').scrollTop = top;
}

function draw(quiet){
  navMini();
  const showSide = !['set','admin','wear','ai'].includes(page);
  $('side').style.display = showSide ? 'flex' : 'none';
  $('main').style.gridColumn = showSide ? '' : '1 / -1';
  $('imp').style.display = (page==='text'||page==='inst') ? '' : 'none';
  $('exp').style.display = (page==='text'||page==='inst') ? '' : 'none';
  $('wearbtn').style.display = page==='kb' ? '' : 'none';
  $('aibtn').style.display = page==='kb' ? '' : 'none';
  $('head').textContent = (PAGES.find(x=>x.id===page)||{}).label || '';
  list();

  const m = $('main');
  m.classList.remove('enter');
  if(!quiet){ void m.offsetWidth; m.classList.add('enter'); }

  if(page==='set') return settings();
  if(page==='admin') return admin();
  if(page==='wear') return wearPage();
  if(page==='ai') return aiPage();

  const b = arr()[cur];
  if(page==='stats' && b) return stats(b);
  if(!b){ m.innerHTML = '<p>Pusto. Kliknij „+ Dodaj”.</p>'; return; }

  let h = `<h4>${$('head').textContent.toUpperCase()}</h4><h1 id="title">${esc(name(b))}</h1><button onclick="del()">Usuń</button>`;
  if(page==='text') h += `<p>W grze: skrót + spacja.</p><div class="card row">
    <div style="width:110px"><label>Prefiks</label><input value="${esc(b.p)}" oninput="set('p',this.value.replace(/\\s/g,''))"></div>
    <div style="flex:1"><label>Polecenie</label><input value="${esc(b.c)}" oninput="set('c',this.value.replace(/\\s/g,''))"></div></div>` + steps(b);
  if(page==='inst') h += `<p>Kliknij pole i wciśnij klawisz.</p><h4>KLAWISZ</h4><div class="card"><label>Wyzwalacz</label>
    <button id="key" onclick="capture()">${b.k || 'Ustaw klawisz'}</button>
    <p><label>Dowolny klawisz lub przycisk myszy (oprócz T, F5, F6). Litery nie działają przy otwartym czacie.</label></p>
    <label><input type="checkbox" ${b.enter?'checked':''} onchange="set('enter',this.checked)"> Wyślij od razu (Enter)</label></div>` + steps(b);
  if(page==='kb') h += `<div class="card"><label>Tytuł</label><input value="${esc(b.title)}" oninput="set('title',this.value)">
    <p><label>Treść (automatycznie przekazywana jako wiedza dla Asystenta AI)</label><textarea rows="14" oninput="set('text',this.value)">${esc(b.text)}</textarea></p></div>`;
  m.innerHTML = h;
}

/* ===== STRONA ASYSTENTA AI ===== */
function renderAiChat(){
  const feed = $('ai-feed');
  if(!feed) return;
  if(!aiChat.length){
    feed.innerHTML = `<div style="margin:auto;text-align:center;color:var(--mute);max-width:440px">
      <div style="font-size:28px;margin-bottom:6px;color:var(--acc)">✦</div>
      <b>Asystent AI Majestic RP</b>
      <p style="font-size:12.5px">Zadaj pytanie o sytuację z gry lub taryfikator kar. Wszystko, co wpiszesz w zakładce <b>Baza wiedzy</b>, jest automatycznie brane pod uwagę.</p>
    </div>`;
    return;
  }
  feed.innerHTML = aiChat.map(m => {
    if(m.role === 'user') return `<div class="msg user">${esc(m.text)}</div>`;
    const cmdsHtml = (m.commands && m.commands.length)
      ? `<div class="msg-cmds">${m.commands.map(c => `
          <div class="cmd-pill">
            <code>${esc(c)}</code>
            <button class="btn-sm" onclick="copyAiCmd(this, ${JSON.stringify(c)})">Kopiuj</button>
            <button class="btn-sm pink" onclick="pywebview.api.ai_paste_game(${JSON.stringify(c)})">Wklej do gry</button>
          </div>`).join('')}</div>`
      : '';
    return `<div class="msg bot ${m.err?'err':''}">${esc(m.text)}${cmdsHtml}</div>`;
  }).join('');
  feed.scrollTop = feed.scrollHeight;
}

async function copyAiCmd(btn, cmd){
  await pywebview.api.uid_copy(cmd);
  const old = btn.textContent;
  btn.textContent = '✓ Skopiowano';
  setTimeout(() => btn.textContent = old, 1200);
}

async function sendAiMsg(){
  const inp = $('ai-inp');
  const btn = $('ai-send');
  const txt = (inp.value || '').trim();
  if(!txt || btn.disabled) return;
  inp.value = '';
  aiChat.push({role:'user', text:txt});
  renderAiChat();
  btn.disabled = true;
  btn.textContent = 'Myślę…';
  try{
    const res = await pywebview.api.ai_ask(txt);
    if(res.ok){
      aiChat.push({role:'bot', text:res.text, commands:res.commands||[]});
    } else {
      aiChat.push({role:'bot', text:res.error, err:true});
    }
  } finally {
    btn.disabled = false;
    btn.textContent = 'Wyślij';
    renderAiChat();
  }
}

function aiPage(){
  const kbCount = (S.kb || []).filter(x => (x.text||'').trim()).length;
  $('main').innerHTML = `
    <div class="ai-wrap">
      <div class="row" style="justify-content:space-between">
        <div>
          <button class="btn-sm" onclick="go('kb')" style="margin-bottom:6px">← Baza wiedzy</button>
          <h4 style="margin:0">BAZA WIEDZY · ASYSTENT AI</h4>
          <h1 style="margin:2px 0 0">Czat regulaminowy</h1>
        </div>
        <div class="row">
          <small style="color:var(--mute)">Notatki w Bazie wiedzy: <b style="color:var(--text)">${kbCount}</b></small>
          <button class="btn-sm" onclick="go('kb')">Edytuj Bazę wiedzy</button>
          <button class="btn-sm" onclick="pywebview.api.open_ai_popup()">Otwórz okno nad grą</button>
          <button class="btn-sm" onclick="aiChat=[];renderAiChat()">Wyczyść czat</button>
        </div>
      </div>
      <div class="ai-feed" id="ai-feed"></div>
      <div class="ai-bar">
        <input id="ai-inp" placeholder="Np. Gracz wylogował się podczas kajdanek, ile jaila?" onkeydown="if(event.key==='Enter')sendAiMsg()">
        <button class="pink" id="ai-send" onclick="sendAiMsg()">Wyślij</button>
      </div>
    </div>
  `;
  renderAiChat();
  pywebview.api.has_ai_key().then(has => {
    if(!has && !aiChat.length){
      aiChat.push({
        role:'bot',
        err:true,
        text:'Nie ustawiono jeszcze klucza API Gemini. Wejdź w Ustawienia -> Asystent AI (Gemini API) i wklej klucz z Google AI Studio.'
      });
      renderAiChat();
    }
  });
}

function moveStep(idx, dir){
  const listArr = arr()[cur].t;
  const target = idx + dir;
  if(target < 0 || target >= listArr.length) return;
  [listArr[idx], listArr[target]] = [listArr[target], listArr[idx]];
  save();
  draw();
}

function steps(b){
  const isSeq = !!b.seq;
  const delayVal = b.delay ?? 700;
  const modeCard = `
    <div class="card">
      <div class="row" style="justify-content:space-between">
        <div>
          <label>Tryb działania wielu kroków</label>
          <select style="margin-top:4px;min-width:240px" onchange="arr()[cur].seq=(this.value==='seq');save();draw()">
            <option value="rand" ${!isSeq?'selected':''}>Losuj jeden wariant</option>
            <option value="seq" ${isSeq?'selected':''}>Wyślij po kolei (sekwencja kroków)</option>
          </select>
        </div>
        ${isSeq ? `
        <div style="width:190px">
          <label>Opóźnienie między krokami (ms)</label>
          <input type="number" min="100" max="10000" step="50" style="margin-top:4px" value="${delayVal}" onchange="arr()[cur].delay=Math.max(100,+this.value||700);save()">
        </div>` : ''}
      </div>
      <p style="margin:8px 0 0"><small style="color:var(--mute)">
        ${isSeq
          ? 'Wszystkie kroki zostaną wysłane jeden po drugim (każdy automatycznie otworzy czat i wyśle Enter).'
          : 'Przy kilku wpisach program wylosuje i wyśle tylko jeden z nich.'}
      </small></p>
    </div>`;

  const itemsHtml = b.t.map((t,i) => `<div class="card"><div class="row" style="justify-content:space-between;margin-bottom:8px">
    <span style="font-size:12px;color:var(--mute);font-weight:600">${isSeq ? `Krok ${i+1}` : `Wariant #${i+1}`}</span>
    <div class="row" style="gap:6px">
      ${i > 0 ? `<button class="btn-sm" title="Przesuń wyżej" onclick="moveStep(${i},-1)">↑</button>` : ''}
      ${i < b.t.length - 1 ? `<button class="btn-sm" title="Przesuń niżej" onclick="moveStep(${i},1)">↓</button>` : ''}
      ${b.t.length > 1 ? `<button class="btn-sm" title="Usuń krok" onclick="arr()[cur].t.splice(${i},1);save();draw()">✕</button>` : ''}
    </div></div>
    <textarea rows="2" placeholder="${isSeq ? 'Wpisz komendę lub tekst dla tego kroku…' : 'Wpisz tekst odpowiedzi…'}" oninput="arr()[cur].t[${i}]=this.value.replace(/\\n/g,' ');list();save()">${esc(t)}</textarea></div>`).join('');

  return `<h4>KROKI / WARIANTY</h4>` + modeCard + itemsHtml
    + `<button class="pink" onclick="arr()[cur].t.push('');save();draw()">+ Dodaj krok</button>`;
}

let grabbing = false;
async function grabKey(btn){
  if(grabbing) return '';
  grabbing = true; btn.textContent = 'Naciśnij dowolny klawisz… (Esc anuluje)';
  const k = await pywebview.api.grab_key();
  grabbing = false; return k;
}
async function capture(){
  const bind = S.instant[cur], k = await grabKey($('key'));
  if(k && S.instant.some(b => b!==bind && b.k===k)) alert('Ten klawisz jest już zajęty.');
  else if(k){ bind.k=k; save(); }
  draw();
}
async function grabUid(btn){
  const k = await grabKey(btn);
  if(k){ S.uid.key=k; save(); }
  btn.textContent = S.uid.key;
}

const log = c => (T && T.log[c.id]) || [];
const ago = t => { const a=new Date(), d=new Date(t*1000); a.setHours(0,0,0,0); d.setHours(0,0,0,0); return Math.round((a-d)/864e5); };
const count = (c,from,to) => log(c).filter(t => ago(t)>=from && ago(t)<=to).length;
const tile = (title,big,note) => `<div class="card" style="flex:1"><label>${title}</label><h1 style="margin:6px 0;font-size:26px">${big}</h1><label>${note}</label></div>`;
const pct = (a,b) => b ? `<span style="color:${a<b?'var(--bad)':'var(--good)'}">${a<b?'':'+'}${Math.round((a-b)/b*100)}%</span>` : '';
const bar = (v,max) => `<div class="track"><i style="width:${max?Math.min(100,v/max*100):0}%"></i></div>`;
const chart = (vals,labels) => `<div class="chart">${vals.map((v,i)=>`<div title="${labels[i]}: ${v}"><i style="height:${v/Math.max(1,...vals)*100}%"></i><small>${labels[i]}</small></div>`).join('')}</div>`;
const act = async (id,what,ts) => { T = await pywebview.api.change(id,what,ts||0); draw(true); };

function stats(c){
  const now = count(c,0,per-1), prev = count(c,per,2*per-1), list = log(c).filter(t => ago(t)<per);
  const hours = Array(24).fill(0), week = Array(7).fill(0);
  list.forEach(t => { const d=new Date(t*1000); hours[d.getHours()]++; week[(d.getDay()+6)%7]++; });
  const days = new Set(log(c).map(ago)); let streak=0; while(days.has(streak)) streak++;
  const sum = (a,b) => hours.slice(a,b).reduce((x,y)=>x+y,0);
  const parts = [['Noc 22–04',sum(22,24)+sum(0,4)],['Rano 04–10',sum(4,10)],['Dzień 10–16',sum(10,16)],['Wieczór 16–22',sum(16,22)]];
  const id = `'${c.id}'`;
  const top = Object.entries(T.use||{}).sort((a,b)=>b[1]-a[1]).slice(0,5);
  $('main').innerHTML = `<input style="font-size:24px;font-weight:700" value="${esc(c.name)}" onchange="S.counters[cur].name=this.value;save();draw(true)">
  <div class="card"><b>Bindy zaliczające +1</b><p>${c.binds.map((x,i)=>`<button onclick="S.counters[cur].binds.splice(${i},1);save();draw(true)">${esc(x)} ✕</button>`).join(' ')}</p>
  <input placeholder="Skrót (.zm / Numpad3) + Enter" onkeydown="if(event.key=='Enter'&&this.value.trim()){S.counters[cur].binds.push(this.value.trim());save();draw(true)}"></div>
  <p>${[[1,'Dzień'],[7,'Tydzień'],[30,'Miesiąc']].map(([n,l])=>`<button class="${per==n?'pink':''}" onclick="per=${n};draw()">${l}</button>`).join(' ')}</p>
  <div class="row">${tile('W okresie', now, pct(now,prev)+' poprzednio: '+prev)}${tile('Razem', log(c).length, 'od początku')}${tile('Średnio / dzień', (now/per).toFixed(1), 'Seria '+streak+' dni')}</div>
  <div class="card"><b>Rozkład godzin</b>${chart(hours, hours.map((_,i)=>i))}</div>
  <div class="card"><b>Pory dnia</b>${parts.map(([l,v])=>`<p>${l}: <b>${v}</b></p>${bar(v,now)}`).join('')}</div>
  <div class="card"><b>Dni tygodnia</b>${chart(week,['Pn','Wt','Śr','Cz','Pt','So','Nd'])}</div>
  <p><button onclick="act(${id},'add')">+1</button> <button onclick="act(${id},'sub')">−1</button>
  <button onclick="act(${id},'today')">Wyczyść dziś</button>
  <button onclick="confirm('Wyzerować historię?')&&act(${id},'all')">Wyzeruj</button>
  <button onclick="confirm('Usunąć licznik?')&&del()">Usuń licznik</button></p>
  <div class="card"><b>Najczęściej używane</b>${top.map(([k,v])=>`<p>${esc(k)} <label>× ${v}</label></p>${bar(v,top[0][1])}`).join('')||'<p><label>Brak danych.</label></p>'}</div>
  <div class="card"><b>Historia</b>${list.slice(-30).reverse().map(t=>`<p class="row" style="justify-content:space-between">${new Date(t*1000).toLocaleString('pl-PL')}<button onclick="act(${id},'del',${t})">✕</button></p>`).join('')||'<p><label>Brak wpisów.</label></p>'}</div>`;
}

const DEF = {acc:'#ff2d6a', bg:'#07060c', panel:'#14121c', dim:40, op:75};
const PRESETS = {
  Royal:        ['#e8b84a','#0a0612','#191028'],
  Night:        ['#8b5cf6','#05040d','#110e22'],
  Aurora:       ['#34f5c5','#050d14','#0c1b27'],
  Sakura:       ['#ff8fc7','#140a12','#261420'],
  Lawa:         ['#ff5a1f','#0d0504','#1f0d09'],
  Lód:          ['#67e8f9','#050b12','#0d1a27'],
  Toksyk:       ['#a3e635','#080c04','#141c0c'],
  Wino:         ['#e11d63','#10040a','#220b16'],
  Malina:   ['#ff2d6a','#07060c','#14121c'],
  Cyberpunk:['#ff2a85','#080510','#140d24'],
  Fiolet:   ['#9b7bff','#0b0a12','#16141f'],
  Ametyst:  ['#c084fc','#0c0714','#181026'],
  Ocean:    ['#22b8cf','#07131a','#0f222c'],
  Błękit:   ['#3b82f6','#070d19','#0e182b'],
  Turkus:   ['#14b8a6','#061413','#0d2422'],
  Las:      ['#37c871','#08120c','#122119'],
  Szmaragd: ['#10b981','#06130e','#0e221a'],
  Złoto:    ['#e8a317','#0f0c07','#1e1910'],
  Bursztyn: ['#f97316','#120a05','#22130b'],
  Krew:     ['#ef4444','#110606','#210d0d'],
  Róż:      ['#f472b6','#12080e','#22101b'],
  Mięta:    ['#2dd4bf','#071413','#102422'],
  Grafit:   ['#94a3b8','#090b0e','#14181f'],
  Śnieg:    ['#e2e8f0','#0a0b0e','#16181e'],
};

function paintHud(acc, bg){
  const p = {acc, bg, nacc:acc, nbg:bg};
  Object.assign(S.hudcfg, p); live(p); renderPreview();
}
function syncHud(){ S.hudcfg.sync = true; paintHud(S.theme.acc, S.theme.panel); }

function theme(){
  const t = S.theme || DEF;
  const r = document.documentElement.style;
  r.setProperty('--acc', t.acc);
  r.setProperty('--bg', t.bg);
  r.setProperty('--panel-solid', t.panel);
  r.setProperty('--panel', BG ? `color-mix(in srgb, ${t.panel} ${t.op ?? 75}%, transparent)` : t.panel);
  r.setProperty('--line', `color-mix(in srgb, ${t.acc} 22%, color-mix(in srgb, ${t.panel} 70%, #ffffff 15%))`);
  document.body.classList.toggle('hasbg', !!BG);
  $('bg').style.backgroundImage = BG ? `linear-gradient(rgba(0,0,0,${(t.dim||40)/100}),rgba(0,0,0,${(t.dim||40)/100})),url("${BG}")` : '';
}
function preset(n){ const [acc,bg,panel]=PRESETS[n]; Object.assign(S.theme,{acc,bg,panel}); theme(); syncHud(); save(); draw(true); }
function upload(el){
  const f = el.files[0]; if(!f) return;
  if(f.size>15e6) return alert('Maks. 15 MB');
  const r = new FileReader();
  r.onload = () => { BG=r.result; pywebview.api.set_bg(BG); theme(); };
  r.readAsDataURL(f);
}

function toggleAcc(id){
  openAcc[id] = !openAcc[id];
  const card = $('acc-' + id);
  if(card){
    card.classList.toggle('open', openAcc[id]);
    if(id === 'hud' && !openAcc[id] && screenEditActive) toggleScreenEdit();
    if(id === 'hud' && openAcc[id]){
      setTimeout(() => renderPreview(), 380);
    }
  }
}

function accSection(id, iconKey, title, subtitle, innerHtml){
  const isOpen = !!openAcc[id];
  return `
  <div class="acc-card ${isOpen?'open':''}" id="acc-${id}">
    <div class="acc-head" onclick="toggleAcc('${id}')">
      <div class="acc-ico">${svgIcon(iconKey)}</div>
      <div class="acc-title">
        <b>${title}</b>
        <small>${subtitle}</small>
      </div>
      <div class="acc-chev">${svgIcon('chev')}</div>
    </div>
    <div class="acc-body">
      <div class="acc-inner">
        <div class="acc-pad">
          ${innerHtml}
        </div>
      </div>
    </div>
  </div>`;
}

function uidSection(){
  const c = S.uid = Object.assign({on:true, key:'MouseX1', auto:'none', tess:''}, S.uid || {});
  pywebview.api.uid_status().then(v => { if($('uid-st')) $('uid-st').textContent = v; });
  pywebview.api.uid_history().then(items => { if($('uid-hist')) $('uid-hist').innerHTML =
    items.map(h => `<div class="w-row"><span>${esc(h.nick)} <label>${esc(h.time)}</label></span>
      <span class="row"><button class="btn-sm" data-v="${esc(h.uid)}" onclick="pywebview.api.uid_copy(this.dataset.v)">UID ${esc(h.uid)}</button>
      <button class="btn-sm" data-v="${esc(h.nick)}" onclick="pywebview.api.uid_copy(this.dataset.v)">Nick</button></span></div>`).join('')
    || '<label>Brak skanów.</label>'; });
  const opt = (v,l,cur) => `<option value="${v}" ${v===cur?'selected':''}>${l}</option>`;
  return `<p class="row" style="justify-content:space-between"><span>Łapacz włączony</span><input type="checkbox" ${c.on?'checked':''} onchange="S.uid.on=this.checked;save()"></p>
    <p><label>Status: <b id="uid-st">…</b></label></p>
    <p><label>Klawisz (przytrzymaj, wyceluj, puść)</label><button style="display:block;width:100%;margin-top:6px;border-style:dashed;font-weight:700" onclick="grabUid(this)">${esc(c.key)}</button></p>
    <p><label>Kopiuj automatycznie po pewnym odczycie</label><select onchange="S.uid.auto=this.value;save()">${opt('none','Nie, wybieram sam',c.auto)}${opt('uid','UID',c.auto)}${opt('nick','Nick',c.auto)}</select></p>
    <p><button class="pink" onclick="pywebview.api.uid_edit()">Ustaw pole na ekranie</button></p>
    <p><label>Ścieżka do tesseract.exe (tylko gdy nie wykrywa)</label><input value="${esc(c.tess)}" onchange="S.uid.tess=this.value.trim();save()"></p>
    <div class="sub-sep">Ostatnie skany</div><div id="uid-hist"></div>`;
}

async function saveAiKeyUi(){
  const inp = $('ai-key-inp');
  const st = $('ai-key-st');
  const val = (inp.value || '').trim();
  if(!val) return alert('Wklej klucz API z Google AI Studio.');
  await pywebview.api.set_ai_key(val);
  inp.value = '';
  st.innerHTML = '<span style="color:var(--good)">✓ Klucz zapisany i zaszyfrowany</span>';
}

/* ===== AKTUALIZACJE ===== */
let UPD = null, updBusy = false;

function updHtml(){
  let status = 'Kliknij „Sprawdź”, aby poszukać nowej wersji.';
  if(updBusy) status = 'Proszę czekać…';
  else if(UPD && UPD.installed) status = `<span style="color:var(--good)">✓ Zainstalowano ${esc(UPD.installed)}. Restartuję…</span>`;
  else if(UPD && UPD.error) status = `<span style="color:var(--bad)">${esc(UPD.error)}</span>`;
  else if(UPD && UPD.newer) status = `Dostępna wersja <b>${esc(UPD.latest)}</b>`;
  else if(UPD) status = '<span style="color:var(--good)">✓ Masz najnowszą wersję</span>';
  const off = updBusy || (UPD && UPD.installed) ? 'disabled' : '';
  return `<p>${UPD ? 'Twoja wersja: <b>' + esc(UPD.current) + '</b><br>' : ''}${status}</p>
    ${UPD && UPD.newer && UPD.notes ? `<p style="white-space:pre-wrap;color:var(--mute)">${esc(UPD.notes)}</p>` : ''}
    <p class="row"><button ${off} onclick="checkUpdate()">Sprawdź</button>
    ${UPD && UPD.newer ? `<button class="pink" ${off} onclick="installUpdate()">Zainstaluj i uruchom ponownie</button>` : ''}</p>`;
}

function updRender(){
  if($('upd-box')) $('upd-box').innerHTML = updHtml();
  $('upd-pill').style.display = UPD && UPD.newer && !UPD.installed ? '' : 'none';
}

async function checkUpdate(){
  if(updBusy) return;
  updBusy = true; updRender();
  try{ UPD = await pywebview.api.update_check(); }
  finally{ updBusy = false; updRender(); }
}

async function installUpdate(){
  if(updBusy) return;
  updBusy = true; updRender();
  try{
    const r = await pywebview.api.update_install();
    if(r.ok) UPD.installed = r.tag; else UPD.error = r.error;
  }
  finally{ updBusy = false; updRender(); }
}

async function openUpdates(){
  await go('set');
  openAcc.upd = true;
  settings();
  setTimeout(() => $('acc-upd').scrollIntoView({behavior:'smooth'}), 100);
}

function settings(){
  pywebview.api.get_email().then(v => { if($('em')) $('em').value=v; });
  pywebview.api.has_ai_key().then(has => {
    if($('ai-key-st')) $('ai-key-st').innerHTML = has
      ? '<span style="color:var(--good)">✓ Klucz API jest zapisany</span>'
      : '<span style="color:var(--bad)">Brak klucza API</span>';
  });
  const t = S.theme || DEF;
  const aiCfg = S.ai = Object.assign({model:'gemini-3.8-flash', prompt:''}, S.ai || {});
  const sw = (k,l) => `<p class="row" style="justify-content:space-between"><span>${l}</span><input type="checkbox" ${S[k]?'checked':''} onchange="S.${k}=this.checked;save()"></p>`;
  const color = (k,l) => `<div class="color-pick-card"><input type="color" value="${t[k]}" oninput="S.theme.${k}=this.value;this.nextElementSibling.querySelector('small').textContent=this.value.toUpperCase();theme();syncHud()" onchange="save()"><div><b>${l}</b><small>${t[k].toUpperCase()}</small></div></div>`;
  const range = (k,l,min,max) => `<p><label style="display:flex;justify-content:space-between"><span>${l}</span><b style="color:var(--text)">${t[k]}%</b></label><input type="range" min="${min}" max="${max}" value="${t[k]}" oninput="S.theme.${k}=+this.value;this.previousElementSibling.querySelector('b').textContent=this.value+'%';theme()" onchange="save()"></p>`;
  const hr = (k,l,a,b,unit='') => `<p><label style="display:flex;justify-content:space-between"><span>${l}</span><b style="color:var(--text)">${S.hudcfg[k]}${unit}</b></label><input type="range" min="${a}" max="${b}" value="${S.hudcfg[k]}" oninput="this.previousElementSibling.querySelector('b').textContent=this.value+'${unit}';hc('${k}',+this.value)" onchange="save()"></p>`;

  const widgetsRows = WIDGET_META.map(it => {
    const wc = (S.hudcfg.widgets && S.hudcfg.widgets[it.key]) || {on:true, scale:100};
    return `<div class="w-row">
      <label style="display:flex;align-items:center;gap:10px;color:var(--text);font-weight:500;cursor:pointer">
        <input type="checkbox" ${wc.on?'checked':''} onchange="liveWidget('${it.key}',{on:this.checked});save()">
        <span>${it.label}</span>
      </label>
      <div class="row" style="gap:8px;min-width:210px">
        <small style="color:var(--mute)">Skala: <b id="sc-${it.key}">${wc.scale||100}%</b></small>
        <input type="range" style="width:130px" min="60" max="200" value="${wc.scale||100}"
          oninput="$('sc-${it.key}').textContent=this.value+'%';liveWidget('${it.key}',{scale:+this.value})" onchange="save()">
      </div>
    </div>`;
  }).join('');

  const secAct = `
    ${sw('on','Bindy włączone')}
    ${sw('gameOnly','Działaj tylko w grze (GTA / RAGE / alt:V)')}
    <p><label>Cel dzienny (reporty)</label><input type="number" min="1" max="999" value="${S.goal}" onchange="S.goal=Math.max(1,+this.value||1);renderPreview();save()"></p>
    <p style="margin-bottom:0"><small style="color:var(--mute)">Szybki przełącznik bindów w dowolnym momencie: <b>F6</b></small></p>
  `;

  // stary model zapisany w ustawieniach podmieniamy na nowy
if (!aiCfg.model || aiCfg.model.startsWith('gemini-2.5')) {
  aiCfg.model = 'gemini-3.8-flash';
  S.ai = Object.assign(S.ai || {}, { model: aiCfg.model });
  save();
}

const secAi = `
    <p style="margin-top:8px"><label>Status klucza: <b id="ai-key-st">Sprawdzanie…</b></label></p>
    <p><label>Klucz API z Google AI Studio</label><input id="ai-key-inp" type="password" placeholder="Wklej nowy klucz API…"></p>
    <p class="row">
      <button class="pink" onclick="saveAiKeyUi()">Zapisz klucz API</button>
      <button onclick="pywebview.api.clear_ai_key();$('ai-key-st').innerHTML='<span style=color:var(--bad)>Usunięto klucz</span>'">Usuń klucz</button>
      <button onclick="pywebview.api.open_ai_popup()">Testuj okno w grze</button>
    </p>
    <p><label>Model Gemini</label>
      <select onchange="S.ai.model=this.value;save()">
        <option value="gemini-3.8-flash" ${aiCfg.model==='gemini-3.8-flash'?'selected':''}>gemini-3.8-flash (zalecany)</option>
        <option value="gemini-3.5-flash-lite" ${aiCfg.model==='gemini-3.5-flash-lite'?'selected':''}>gemini-3.5-flash-lite (szybszy i lżejszy)</option>
      </select>
    </p>
    <p style="margin-bottom:0"><label>Instrukcja systemowa dla AI (do niej automatycznie doklejane są notatki z Bazy Wiedzy)</label>
      <textarea rows="4" oninput="S.ai.prompt=this.value;save()">${esc(aiCfg.prompt)}</textarea>
    </p>
  `;
  const secHud = `
    ${sw('hud','Nakładka HUD aktywna')}

    <div class="sub-sep">Pozycja i podgląd na żywo</div>
    <p style="margin-top:0"><label>Przeciągaj pigułki na podglądzie poniżej albo złap je bezpośrednio na ekranie nad grą/pulpitem.</label></p>
    <div id="pv"></div>
    <p class="row" style="margin-top:12px">
      <button id="btn-screen-edit" class="${screenEditActive?'pink':''}" onclick="toggleScreenEdit()">${screenEditActive?'✓ Zakończ przesuwanie na ekranie':'Przesuwaj bezpośrednio na ekranie'}</button>
      <button onclick="resetPos()">Resetuj pozycje i skalę</button>
      <button onclick="pywebview.api.notify_test()">Test powiadomienia</button>
    </p>

    <div class="sub-sep">Moduły nakładki (włącz / skaluj osobno)</div>
    ${widgetsRows}

    <div class="sub-sep">Wygląd pigułek HUD</div>
    <p style="margin-top:0"><small style="color:var(--mute)">Kolory pigułek i powiadomienia zmieniają się razem z wyglądem aplikacji (zakładka „Wygląd i tło aplikacji”).</small></p>
    ${hr('opacity','Krycie tła nakładek',60,255,'')}
    ${hr('radius','Zaokrąglenie rogów',0,100,'%')}

    <div class="sub-sep">Powiadomienie o reporcie (+1)</div>
    ${[['notify','Pokazuj powiadomienie po akcji'],['nsound','Dźwięk powiadomienia']].map(([k,l])=>`<p class="row" style="justify-content:space-between"><span>${l}</span><input type="checkbox" ${S.hudcfg[k]?'checked':''} onchange="hc('${k}',this.checked);save()"></p>`).join('')}
    <p><label>Treść powiadomienia</label><input value="${esc(S.hudcfg.ntext)}" oninput="hc('ntext',this.value)" onchange="save()"></p>
    ${hr('ntime','Czas wyświetlania',1,10,'s')}
  `;

  const secAdmin = `
    <p style="margin-top:8px"><label>Gdzie otwierać panel</label>
    <select onchange="mode(this.value)"><option value="inside" ${S.panelMode=='inside'?'selected':''}>W oknie bindera</option><option value="window" ${S.panelMode=='window'?'selected':''}>Osobne okno</option></select></p>
    <p><label>Adres panelu</label><input value="${esc(S.panel)}" onchange="S.panel=this.value.trim();save();pywebview.api.panel_reset()"></p>
    <div class="sub-sep">Autouzupełnianie logowania (szyfrowane DPAPI)</div>
    <p><label>Email</label><input id="em" type="email"></p>
    <p><label>Hasło</label><input id="pw" type="password"></p>
    <p class="row" style="margin-bottom:0">
      <button class="pink" onclick="saveLogin()">Zapisz logowanie</button>
      <button onclick="pywebview.api.clear_login();$('em').value='';$('lg').textContent='Usunięto'">Usuń dane</button>
      <label id="lg"></label>
    </p>
  `;

  const secTheme = `
    <div class="sub-sep" style="margin-top:6px;padding-top:4px;border-top:none">Gotowe motywy kolorystyczne (24 palety)</div>
    <div class="swatch-grid">${Object.entries(PRESETS).map(([n,[a,b,p]])=>{
      const isAct = (t.acc||'').toLowerCase()===a.toLowerCase() && (t.panel||'').toLowerCase()===p.toLowerCase();
      return `<button class="swatch ${isAct?'active':''}" onclick="preset('${n}')" style="background:linear-gradient(135deg, ${p}, color-mix(in srgb, ${a} 18%, ${b}));border-color:${isAct?a:'color-mix(in srgb, '+a+' 45%, transparent)'}"><span class="swatch-dot" style="background:${a};color:${a}"></span><span>${n}</span></button>`;
    }).join('')}</div>
    <div class="row" style="margin-bottom:6px">${color('acc','Akcent główny')}${color('bg','Tło aplikacji')}${color('panel','Karty i panele')}</div>

    <div class="sub-sep">Własne tło (tapeta)</div>
    <p class="row">
      <label class="btn pink">Wybierz obrazek<input type="file" accept="image/*" hidden onchange="upload(this)"></label>
      <button onclick="BG='';pywebview.api.set_bg('');theme()">Usuń tło</button>
    </p>
    ${range('dim','Przyciemnienie tapety',0,90)}
    ${range('op','Krycie paneli na tapecie',20,100)}
    <p style="margin-bottom:0"><button onclick="S.theme={...DEF};theme();syncHud();save();draw(true)">Przywróć domyślne kolory</button></p>
  `;

  $('main').innerHTML = `
    <h1>Ustawienia</h1>
    ${accSection('act', 'bolt', 'Działanie i bindy', 'Włącznik główny, tryb gry oraz dzienny cel reportów', secAct)}
    ${accSection('ai', 'spark', 'Asystent AI (Gemini API)', 'Klucz API, wybór modelu i instrukcja dla Bazy Wiedzy', secAi)}
    ${accSection('hud', 'hud', 'Nakładka HUD i powiadomienia', 'Rozmieszczenie pigułek (w tym przycisk AI w grze), skala i alert +1', secHud)}
    ${accSection('admin', 'shield', 'Admin Panel i logowanie', 'Tryb wyświetlania panelu, adres URL oraz zapisane hasło', secAdmin)}
    ${accSection('uid', 'bolt', 'Łapacz UID', 'Skan nicku i UID z ekranu', uidSection())}
    ${accSection('theme', 'palette', 'Wygląd i tło aplikacji', 'Motywy kolorystyczne, własna tapeta i przezroczystość', secTheme)}
    ${accSection('upd', 'zap', 'Aktualizacje', 'Pobieranie nowych wersji z GitHuba', `<div id="upd-box">${updHtml()}</div>`)}
  `;

  renderPreview();
  pywebview.api.screen_info().then(v => { SCR = v; renderPreview(); });
}

async function showPanel(on){
  await pywebview.api.panel_view(on && S.panelMode==='inside', 56 * (devicePixelRatio||1));
  if(on) await pywebview.api.open_panel();
}
addEventListener('resize', () => { if(page==='admin') showPanel(true); });

const WCATS = [['top','Góra'],['legs','Dół'],['undershirt','Podkoszulki'],['shoes','Obuwie'],['watch','Zegarki'],['mask','Maski'],['decal','Naszywki'],['accessory','Akcesoria'],['head','Nakrycie głowy'],['bag','Plecaki'],['glasses','Okulary'],['ear','Uszy'],['gloves','Rękawice']];
const WCDN = 'https://cdn.majestic-files.net/public/master/static/clothesImages/';
let CL = null, CLK = {}, wear = {g:'all', cat:'all', q:'', limit:120};
const wcat = c => (WCATS.find(x => x[0]===c) || [0,c])[1];

function wearPrep(){
  CLK = {};
  (CL.items||[]).forEach(it => {
    it.k = it.g + '-' + it.c + '-' + it.i;
    it.s = (it.n + ' ' + (it.v||[]).map(x => x[1]).join(' ') + ' ' + it.i + ' ' + wcat(it.c)).toLowerCase();
    CLK[it.k] = it;
  });
}

function wearFiltered(){
  const toks = wear.q.toLowerCase().split(' ').filter(Boolean);
  return (CL.items||[]).filter(it =>
    (wear.g==='all' || it.g===wear.g) && (wear.cat==='all' || it.c===wear.cat) && toks.every(t => it.s.includes(t)));
}

function wearChrome(){
  const its = CL.items || [];
  $('wr-g').innerHTML = [['all','Wszystkie'],['m','Mężczyzna'],['f','Kobieta']].map(([k,l]) =>
    `<button class="wchip ${wear.g===k?'sel':''}" onclick="wear.g='${k}';wear.limit=120;wearChrome();wearGrid()">${l}</button>`).join('');
  const base = its.filter(it => wear.g==='all' || it.g===wear.g);
  const cnt = {};
  base.forEach(it => cnt[it.c] = (cnt[it.c]||0) + 1);
  $('wr-c').innerHTML = [['all','Wszystko']].concat(WCATS).map(([k,l]) => {
    const n = k==='all' ? base.length : (cnt[k]||0);
    return `<button class="wchip ${wear.cat===k?'sel':''}" onclick="wear.cat='${k}';wear.limit=120;wearChrome();wearGrid()">${l} <small>${n}</small></button>`;
  }).join('');
  const bad = Object.entries(CL.info||{}).filter(([k,v]) => v[1]!=null && v[0]<v[1]);
  $('wr-info').textContent = its.length
    ? `${its.length} pozycji · aktualizacja: ${new Date(CL.updated*1000).toLocaleString('pl-PL')}` + (bad.length ? ` · UWAGA: niekompletne kategorie: ${bad.length} (${bad.map(([k,v]) => k+' '+v[0]+'/'+v[1]).join(', ')})` : '')
    : 'Brak pobranej listy.';
}

function wearGrid(){
  const f = wearFiltered(), shown = f.slice(0, wear.limit);
  $('wr-grid').innerHTML = shown.map(it => {
    const nv = (it.v||[]).length;
    const img = it.t ? `<img loading="lazy" src="${WCDN}${it.t}.webp" onerror="this.style.display='none'">` : '<small>brak zdjęcia</small>';
    return `<div class="wcard" onclick="wearOpen('${it.k}')"><div class="wimg">${img}</div><b>${esc(it.n)}</b><small>${wcat(it.c)} · ${it.g==='m'?'M':'K'} · ID ${it.i}${nv>1?' · '+nv+' kolorów':''}</small></div>`;
  }).join('') || '<p>Nic nie znaleziono.</p>';
  $('wr-more').innerHTML = f.length > shown.length
    ? `<p style="text-align:center"><button onclick="wear.limit+=120;wearGrid()">Pokaż więcej (${f.length-shown.length})</button></p>`
    : (f.length ? `<p style="color:var(--mute);font-size:12px">Wyświetlono ${f.length}</p>` : '');
}

function wearOpen(k){
  const it = CLK[k];
  if(!it) return;
  $('wr-modal').innerHTML = `<div class="wmodal" onclick="wearClose()"><div class="wbox" onclick="event.stopPropagation()">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">${esc(it.n)}</h2><button onclick="wearClose()">✕</button></div>
    <p style="color:var(--mute)">${wcat(it.c)} · ${it.g==='m'?'Mężczyzna':'Kobieta'} · ID ${it.i} · autoryzowane w agencjach rządowych</p>
    <div class="wvars">${(it.v||[]).map(v => `<div class="wv"><div class="wimg"><img src="${WCDN}${v[2]}.webp"></div><small>${v[0]}: ${esc(v[1])}</small></div>`).join('') || '<p>Brak zdjęć.</p>'}</div>
  </div></div>`;
}
function wearClose(){ const m = $('wr-modal'); if(m) m.innerHTML = ''; }

async function wearRefresh(){
  await pywebview.api.clothes_refresh();
  wearPoll();
}

async function wearPoll(){
  if(page !== 'wear') return;
  const s = await pywebview.api.clothes_status();
  const st = $('wr-st');
  if(!st) return;
  if(s.running){
    st.innerHTML = `<div class="card"><label>Pobieranie listy… ${esc(s.msg)} (${s.done}/${s.total})</label>${bar(s.done, s.total)}</div>`;
    $('wr-ref').disabled = true;
    setTimeout(wearPoll, 700);
    return;
  }
  $('wr-ref').disabled = false;
  if(s.error){
    st.innerHTML = `<div class="card"><label style="color:var(--bad)">Błąd: ${esc(s.error)}</label></div>`;
    return;
  }
  st.innerHTML = '';
  CL = await pywebview.api.clothes_get();
  wearPrep(); wearChrome(); wearGrid();
}

async function wearPage(){
  const m = $('main');
  m.innerHTML = '<h4>BAZA WIEDZY</h4><h1>Ubrania rządowe</h1><p>Ładowanie…</p>';
  if(!CL){ CL = await pywebview.api.clothes_get(); wearPrep(); }
  if(page !== 'wear') return;
  m.innerHTML = `<button onclick="go('kb')" style="margin-bottom:10px">← Baza wiedzy</button><h4>BAZA WIEDZY</h4><h1>Ubrania rządowe</h1>
    <p>Odzież autoryzowana w agencjach rządowych (źródło: Majestic Wiki). <span id="wr-info"></span></p>
    <div class="row" style="margin-bottom:10px"><div id="wr-g" class="row" style="gap:6px"></div><span style="flex:1"></span><button id="wr-ref" onclick="wearRefresh()">Odśwież listę</button></div>
    <div id="wr-c" class="row" style="gap:6px;flex-wrap:wrap;margin-bottom:10px"></div>
    <input id="wr-q" placeholder="Szukaj po nazwie, kolorze lub ID…" value="${esc(wear.q)}" oninput="wear.q=this.value;wear.limit=120;wearGrid()">
    <div id="wr-st"></div><div id="wr-grid" class="wgrid"></div><div id="wr-more"></div><div id="wr-modal"></div>`;
  wearChrome(); wearGrid();
  const s = await pywebview.api.clothes_status();
  if(s.running) wearPoll();
  else if(!(CL.items||[]).length) wearRefresh();
}

function admin(){
  $('main').innerHTML = `<h1>Admin Panel</h1>
  <p>${S.panelMode==='inside'?'Panel ładuje się w oknie.':'Panel w osobnym oknie.'} F5 odświeża.</p>
  <p class="row"><button class="pink" onclick="showPanel(true)">Otwórz panel</button>
  <button onclick="pywebview.api.panel_reload()">Odśwież (F5)</button></p>`;
}
async function mode(v){ S.panelMode=v; await save(); await pywebview.api.panel_reset(); }
async function saveLogin(){
  if(!$('em').value||!$('pw').value) return alert('Wpisz email i hasło.');
  await pywebview.api.set_login($('em').value,$('pw').value);
  $('pw').value=''; $('lg').textContent='Zapisano';
}

function set(k,v){ const b=arr()[cur]; b[k]=v; if($('title')) $('title').textContent=name(b); list(); save(); }
function add(){
  arr().unshift(page==='stats'?{id:String(Date.now()),name:'Nowy licznik',binds:[]}
    : page==='text'?{p:'.',c:'',t:[''],seq:false,delay:700}
    : page==='inst'?{k:'',t:[''],enter:true,seq:false,delay:700}
    : {title:'',text:''});
  cur=0; $('q').value=''; save(); draw();
}
function del(){ arr().splice(cur,1); cur=0; save(); draw(); }

async function imp(el){
  let sect = null;
  for(const raw of (await el.files[0].text()).split(/\r?\n/)){
    const line = raw.trim();
    if(!line) continue;
    if(line[0] === '#'){ sect = /instant/i.test(line) ? 'inst' : 'text'; continue; }
    if(sect && sect !== page) continue;
    if(page==='inst'){
      const x = line.match(/^([A-Za-z0-9]+)\s*[=|;\s]\s*(.+)$/);
      if(x){ const old=S.instant.find(b=>b.k.toLowerCase()==x[1].toLowerCase()); const ts = x[2].split(/\s*\|\s*/); if(old) old.t=ts; else S.instant.push({k:x[1],t:ts,enter:true,seq:false,delay:700}); }
      continue;
    }
    const m = line.match(/^\.?([^\s=|;]+)(?:\s*[=|;]\s*|\s+)(.+)$/);
    if(!m) continue;
    const old = S.binds.find(b=>b.p==='.'&&b.c===m[1]);
    const ts = m[2].split(/\s*\|\s*/);
    if(old) old.t=ts; else S.binds.push({p:'.',c:m[1],t:ts,seq:false,delay:700});
  }
  el.value=''; save(); draw();
}
async function exportBinds(){
  const ok = await pywebview.api.export_binds();
  if(ok){
    $('toast').classList.add('show');
    clearTimeout(timer);
    timer = setTimeout(() => $('toast').classList.remove('show'), 1100);
  }
}

addEventListener('pywebviewready', async () => {
  S = await pywebview.api.load();
  T = await pywebview.api.stats();
  S.theme = Object.assign({}, DEF, S.theme||{});
  if(!S.theme.acc) S.theme.acc = DEF.acc;
  BG = await pywebview.api.get_bg();
  theme();
  if(S.hudcfg) syncHud();
  if(S.treeLayout) layout = {...DEFAULT_LAYOUT, ...S.treeLayout};
  await new Promise(r => setTimeout(r, 2400));
  $('splash').classList.add('out');
  setTimeout(() => $('splash').remove(), 700);
  buildTree(true);
  initTreeInteractions();
  requestAnimationFrame(() => centerCam());
  updateStatus();
  checkUpdate();
  setInterval(async () => {
    try{
      const on = await pywebview.api.get_on();
      if(on !== S.on){ S.on = on; if(page==='set') draw(true); }
      if(page==='set'){
        T = await pywebview.api.stats();
        const freshW = await pywebview.api.get_widgets();
        if(freshW){ S.hudcfg.widgets = freshW; renderPreview(); }
      }
    }catch(e){}
    if((page==='stats') && !['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){
      T = await pywebview.api.stats(); list(); draw(true);
    }
    updateStatus();
  }, 1500);
});
</script>"""


def hard_exit():
    """Natychmiast kończy cały proces, żeby nic nie zostało w tle."""
    log.info("Zamykanie bindera - koniec wszystkich zadań.")
    try:
        logging.shutdown()
    except Exception:
        pass
    os._exit(0)


def main():
    ensure_single_instance()
    log.info("Uruchamianie Bindera (v3.3 - Natywny HUD GDI+ + Asystent AI Gemini)…")

    keyboard.on_press(on_key)
    threading.Thread(target=clock_loop, daemon=True, name="clock").start()
    threading.Thread(target=watch_keys, daemon=True, name="keys").start()
    threading.Thread(target=overlay_thread_main, daemon=True, name="native_hud").start()
    threading.Thread(target=panel_loop, daemon=True, name="panel").start()

    def uid_set(patch):
        with lock:
            state.setdefault("uid", {}).update(patch)
            atomic_json_write(DATA_FILE, state)

    state.setdefault("uid", dict(uid_catcher.DEFAULT))
    uid_catcher.start(lambda: state.get("uid", {}), uid_set, _set_clipboard_text,
                      lambda: (not state.get("gameOnly", True) or in_game())
                      and not (chat_open and typing_key(state["uid"].get("key", ""))), BASE_DIR, log)

    main_window = webview.create_window(
        "Binder - Majestic RP",
        html=HTML,
        js_api=Api(),
        width=1200,
        height=780,
    )

    def close_all():
        # Zamknięcie głównego okna = pełne zakończenie bindera (nakładka HUD, łapacz UID, wątki, hooki klawiszy)
        try:
            keep_stats()
        except Exception:
            pass
        try:
            close_ai_popup()
        except Exception:
            pass
        global panel_window
        if panel_window:
            try:
                panel_window.destroy()
            except Exception:
                pass
        hard_exit()

    main_window.events.closed += close_all
    webview.start(
        private_mode=False,
        icon=str(ICON_FILE) if ICON_FILE.exists() else None,
    )
    hard_exit()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("Krytyczny błąd przy starcie")
        raise