import os
import re
import sys
import csv
import json
import time
import queue
import random
import ctypes
import threading
import subprocess
import winsound
import tkinter as tk
from ctypes import wintypes
from tkinter import ttk, messagebox, simpledialog, filedialog

import pydirectinput

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RegionHelper.App")
except Exception:
    pass

APP_TITLE = "Region Helper"
OTHER = "Другое (выбрать .exe)..."
CONNECT_WAIT = 15
ROBLOX_PROCESS = "RobloxPlayerBeta.exe"
AFK_MIN, AFK_MAX = 60, 180
STATE_THRESHOLD = 20
CALIBRATE_SECONDS = 7

KNOWN_APPS = {
    "incy":        {"title": ["incy"], "exe": ["Incy.exe"],
                    "paths": [r"C:\Program Files\Incy\Incy.exe", r"%LOCALAPPDATA%\Programs\Incy\Incy.exe"]},
    "happ":        {"title": ["happ"], "exe": ["Happ.exe"],
                    "paths": [r"C:\Program Files\Happ\Happ.exe", r"%LOCALAPPDATA%\Programs\Happ\Happ.exe"]},
    "hiddify":     {"title": ["hiddify"], "exe": ["Hiddify.exe"],
                    "paths": [r"C:\Program Files\Hiddify\Hiddify.exe", r"%LOCALAPPDATA%\Programs\Hiddify\Hiddify.exe"]},
    "v2rayn":      {"title": ["v2rayn"], "exe": ["v2rayN.exe"], "paths": []},
    "nekoray":     {"title": ["nekoray", "nekobox"], "exe": ["nekoray.exe", "nekobox.exe"], "paths": []},
    "throne":      {"title": ["throne"], "exe": ["Throne.exe"], "paths": []},
    "clash-verge": {"title": ["clash verge"], "exe": ["clash-verge.exe"],
                    "paths": [r"C:\Program Files\Clash Verge\clash-verge.exe"]},
    "karing":      {"title": ["karing"], "exe": ["karing.exe"], "paths": []},
    "flclash":     {"title": ["flclash"], "exe": ["FlClash.exe"], "paths": []},
    "amnezia":     {"title": ["amneziavpn", "amnezia"], "exe": ["AmneziaVPN.exe"],
                    "paths": [r"C:\Program Files\AmneziaVPN\AmneziaVPN.exe"]},
    "wireguard":   {"title": ["wireguard"], "exe": ["wireguard.exe"],
                    "paths": [r"C:\Program Files\WireGuard\wireguard.exe"]},
    "outline":     {"title": ["outline"], "exe": ["Outline.exe"], "paths": []},
    "proton":      {"title": ["proton vpn", "protonvpn"], "exe": ["ProtonVPN.exe"],
                    "paths": [r"C:\Program Files\Proton\VPN\ProtonVPN.exe"]},
    "nord":        {"title": ["nordvpn"], "exe": ["NordVPN.exe"],
                    "paths": [r"C:\Program Files\NordVPN\NordVPN.exe"]},
    "windscribe":  {"title": ["windscribe"], "exe": ["Windscribe.exe"],
                    "paths": [r"C:\Program Files\Windscribe\Windscribe.exe"]},
    "mullvad":     {"title": ["mullvad vpn"], "exe": ["Mullvad VPN.exe"],
                    "paths": [r"C:\Program Files\Mullvad VPN\Mullvad VPN.exe"]},
    "surfshark":   {"title": ["surfshark"], "exe": ["Surfshark.exe"],
                    "paths": [r"C:\Program Files (x86)\Surfshark\Surfshark.exe"]},
}

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "RegionHelper")
    os.makedirs(BASE_DIR, exist_ok=True)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


CONFIG_FILE = os.path.join(BASE_DIR, "vpn_clicks.json")
OLD_V3_FILE = os.path.join(BASE_DIR, "incy_clicks_v3.json")

DEFAULT_SETTINGS = {
    "app": "incy", "server": "Amsterdam", "place": "142823291", "minutes": "60",
    "use_vpn": True, "check_state": True, "close_roblox": False, "close_all": True,
}

pydirectinput.PAUSE = 0.05

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

root = None
APP = {}
S = {}
ui_q = queue.Queue()
stop_event = threading.Event()


class Stopped(Exception):
    pass


def log(msg):
    ui_q.put(("log", msg))


def set_status(msg):
    ui_q.put(("status", msg))


def ui_call(fn):
    holder = {}
    ev = threading.Event()
    ui_q.put(("call", fn, holder, ev))
    while not ev.wait(0.2):
        if stop_event.is_set():
            raise Stopped()
    if "e" in holder:
        raise holder["e"]
    return holder.get("v")


def nap(seconds):
    end = time.time() + seconds
    while True:
        if stop_event.is_set():
            raise Stopped()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.1, left))


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def cursor_pos():
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def move_to(x, y):
    user32.SetCursorPos(int(x), int(y))


def mouse_click_at(x, y):
    move_to(x, y)
    nap(0.3)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    nap(0.8)


def wheel(notches):
    w, h = screen_size()
    move_to(w // 2 + 100, h // 2)
    nap(0.2)
    step = 120 if notches > 0 else -120
    for _ in range(abs(int(notches))):
        user32.mouse_event(0x0800, 0, 0, step & 0xFFFFFFFF, 0)
        nap(0.08)
    nap(1.3)


def scroll_top():
    wheel(40)


def do_scroll(sc):
    if not sc:
        return
    if sc.get("top"):
        scroll_top()
    if sc.get("down"):
        wheel(-sc["down"])


def pixel_at(x, y):
    hdc = user32.GetDC(0)
    c = gdi32.GetPixel(hdc, int(x), int(y))
    user32.ReleaseDC(0, hdc)
    if c == -1 or c == 0xFFFFFFFF:
        return (0, 0, 0)
    return (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)


def sample_state(cx, cy):
    pts = []
    for dy in (-40, -20, 0, 20, 40):
        for dx in (-40, -20, 0, 20, 40):
            pts.append(pixel_at(cx + dx, cy + dy))
    return pts


def state_diff(a, b):
    total, n = 0, 0
    for p, q in zip(a, b):
        for i in range(3):
            total += abs(p[i] - q[i])
            n += 1
    return total / max(n, 1)


def get_pids(image_name):
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="cp866", errors="ignore",
    ).stdout
    pids = []
    for row in csv.reader(out.splitlines()):
        if len(row) > 1 and row[0].lower() == image_name.lower():
            try:
                pids.append(int(row[1]))
            except ValueError:
                pass
    return pids


def list_windows():
    found = []

    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            area = max(r.right - r.left, 0) * max(r.bottom - r.top, 0)
            found.append((hwnd, buf.value, pid.value, area))
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found


def bring_to_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.keybd_event(0x12, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)


def load_store():
    store = {"apps": {}, "settings": dict(DEFAULT_SETTINGS)}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                store.update(json.load(f))
        except Exception:
            pass
    store.setdefault("apps", {})
    merged = dict(DEFAULT_SETTINGS)
    merged.update(store.get("settings", {}))
    store["settings"] = merged
    if "incy" not in store["apps"] and os.path.exists(OLD_V3_FILE):
        try:
            with open(OLD_V3_FILE, encoding="utf-8") as f:
                old = json.load(f)
            store["apps"]["incy"] = {
                "steps": [{"scroll": {"top": True, "down": old["notches"]}, "pos": old["amsterdam"]}],
                "connect": {"scroll": {"top": True, "down": 0}, "pos": old["shield"],
                            "baseline": old["baseline"]},
                "screen": old["screen"],
            }
            save_store(store)
        except Exception:
            pass
    return store


def save_store(store):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False)


def resolve_app(name, store):
    if name == OTHER:
        path = ui_call(lambda: filedialog.askopenfilename(
            parent=root, title="Выберите .exe VPN-приложения", filetypes=[("Программы", "*.exe")]))
        if not path:
            raise Stopped()
        key = os.path.splitext(os.path.basename(path))[0].lower()
        title = ui_call(lambda: simpledialog.askstring(
            APP_TITLE, "Слово из названия окна этого приложения:", initialvalue=key, parent=root))
        if not title:
            raise Stopped()
        info = {"title": [title.strip().lower()], "exe": [os.path.basename(path)], "paths": [path]}
        store["apps"].setdefault(key, {})["custom"] = info
        save_store(store)
        return key, info
    if name in KNOWN_APPS:
        return name, dict(KNOWN_APPS[name])
    custom = store["apps"].get(name, {}).get("custom")
    if custom:
        return name, custom
    raise RuntimeError(f"Приложение «{name}» не найдено в настройках.")


def app_pids(info):
    pids = set()
    for e in info["exe"]:
        pids.update(get_pids(e))
    return pids


def find_app_window(info):
    pids = app_pids(info)
    rx = re.compile("|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in info["title"]), re.I)
    best, best_score = None, -1
    for hwnd, title, pid, area in list_windows():
        if not title:
            continue
        by_title = bool(rx.search(title))
        if not (by_title or pid in pids):
            continue
        score = area + (10 ** 9 if by_title else 0)
        if score > best_score:
            best, best_score = hwnd, score
    return best


def wait_app_window(info, timeout=40):
    start = time.time()
    while time.time() - start < timeout:
        hwnd = find_app_window(info)
        if hwnd:
            return hwnd
        nap(1)
    return None


def find_start_menu_shortcut(keywords):
    roots = [
        os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
        os.path.expandvars(r"%AppData%\Microsoft\Windows\Start Menu\Programs"),
    ]
    for base in roots:
        for dirpath, _dirs, files in os.walk(base):
            for fn in files:
                low = fn.lower()
                if low.endswith(".lnk") and any(k in low for k in keywords):
                    if "uninstall" in low or "удал" in low:
                        continue
                    return os.path.join(dirpath, fn)
    return None


def start_vpn_app(name, info, store):
    if app_pids(info) or find_app_window(info):
        log(f"{name}: уже запущен.")
    else:
        target = None
        saved = store["apps"].get(name, {}).get("path")
        for p in ([saved] if saved else []) + info["paths"]:
            p = os.path.expandvars(p)
            if os.path.exists(p):
                target = p
                break
        if target is None:
            target = find_start_menu_shortcut(info["title"])
        if target is None:
            target = ui_call(lambda: filedialog.askopenfilename(
                parent=root, title=f"Не нашёл {name}. Укажите .exe", filetypes=[("Программы", "*.exe")]))
            if not target:
                raise Stopped()
            store["apps"].setdefault(name, {})["path"] = target
            save_store(store)
        log(f"Запускаю {name}...")
        os.startfile(target)
        nap(5)

    hwnd = wait_app_window(info)
    if hwnd is None:
        names = [t for _h, t, _p, _a in list_windows() if t]
        raise RuntimeError(
            "Не нашёл окно приложения. Если оно свёрнуто в трей, откройте его вручную и запустите снова. "
            "Видимые окна: " + "; ".join(names[:12]))
    return hwnd


def focus_app():
    hwnd = find_app_window(APP)
    if not hwnd:
        raise RuntimeError("Окно VPN-приложения пропало.")
    user32.ShowWindow(hwnd, 9)
    user32.ShowWindow(hwnd, 3)
    bring_to_front(hwnd)
    nap(1.5)


def capture_point(prompt, prep=None, sample=False):
    text = (f"{prompt}\n\nПосле нажатия OK окно скроется. У вас {CALIBRATE_SECONDS} сек, "
            "чтобы навести мышь. Каждую секунду писк, длинный писк означает, что позиция записана.")
    ui_call(lambda: messagebox.showinfo(APP_TITLE, text, parent=root))
    ui_call(root.withdraw)
    try:
        focus_app()
        if prep:
            prep()
        for _ in range(CALIBRATE_SECONDS):
            winsound.Beep(800, 80)
            nap(0.9)
        x, y = cursor_pos()
        winsound.Beep(1500, 400)
        baseline = None
        if sample:
            w, h = screen_size()
            move_to(w - 30, h // 2)
            nap(0.8)
            baseline = sample_state(x, y)
    finally:
        ui_call(root.deiconify)
    log(f"Записано: x={x}, y={y}")
    return (x, y), baseline


def calibrate(name):
    log(f"Настройка кликов для «{name}». VPN в приложении должен быть выключен.")
    label = S["server"]
    n = ui_call(lambda: simpledialog.askinteger(
        APP_TITLE, f"Сколько кликов нужно, чтобы выбрать сервер «{label}»\n(до кнопки подключения)?",
        initialvalue=1, minvalue=0, maxvalue=6, parent=root))
    if n is None:
        raise Stopped()

    steps, used_scroll = [], False
    for i in range(n):
        down = ui_call(lambda i=i: simpledialog.askinteger(
            APP_TITLE,
            f"Клик {i + 1} из {n}.\nСколько щелчков колеса вниз нужно перед этим кликом?\n"
            "0 = не прокручивать (страница сначала сама пролистается в самый верх).",
            initialvalue=0, minvalue=0, maxvalue=40, parent=root))
        if down is None:
            raise Stopped()
        sc = {"top": True, "down": down} if down > 0 else None
        pos, _ = capture_point(
            f"Клик {i + 1} из {n}: наведите мышь на нужный элемент (например, на сервер «{label}» в списке).",
            prep=lambda sc=sc: do_scroll(sc))
        steps.append({"scroll": sc, "pos": list(pos)})
        used_scroll = used_scroll or bool(sc)

    csc = None
    if used_scroll:
        go_top = ui_call(lambda: messagebox.askyesno(
            APP_TITLE, "Перед нажатием кнопки подключения вернуть страницу в самый верх?",
            default="yes", parent=root))
        if go_top:
            csc = {"top": True, "down": 0}

    pos, baseline = capture_point(
        "Кнопка подключения: наведите мышь в центр кнопки, которая включает VPN.",
        prep=lambda: do_scroll(csc), sample=True)

    return {
        "steps": steps,
        "connect": {"scroll": csc, "pos": list(pos), "baseline": [list(p) for p in baseline]},
        "screen": list(screen_size()),
    }


def run_vpn(prof):
    focus_app()
    for i, st in enumerate(prof["steps"], 1):
        do_scroll(st["scroll"])
        mouse_click_at(*st["pos"])
        log(f"Клик {i}/{len(prof['steps'])} выполнен.")

    c = prof["connect"]
    do_scroll(c["scroll"])
    w, h = screen_size()
    move_to(w - 30, h // 2)
    nap(1.0)

    already = False
    if S["check_state"]:
        cur = sample_state(*c["pos"])
        diff = state_diff([tuple(p) for p in c["baseline"]], cur)
        log(f"Проверка состояния кнопки: отличие {diff:.1f} (порог {STATE_THRESHOLD})")
        already = diff > STATE_THRESHOLD

    if already:
        log("VPN уже включён или подключается, кнопку не нажимаю.")
    else:
        mouse_click_at(*c["pos"])
        log("Нажал кнопку подключения.")

    log(f"Жду {CONNECT_WAIT} сек, пока подключится VPN...")
    nap(CONNECT_WAIT)


def roblox_hwnd():
    h = user32.FindWindowW("WINDOWSCLIENT", "Roblox")
    return h or None


def roblox_running():
    return bool(get_pids(ROBLOX_PROCESS))


def start_game():
    log(f"Запускаю игру (ID {S['place']}) через приложение Roblox...")
    os.startfile(f"roblox://experiences/start?placeId={S['place']}")


def wait_for_roblox(timeout=180):
    log("Жду окно игры...")
    start = time.time()
    while time.time() - start < timeout:
        if roblox_hwnd():
            log("Игра запущена, жду загрузку карты...")
            nap(30)
            return
        nap(2)
    raise RuntimeError("Окно Roblox не появилось. Проверьте, что приложение установлено и аккаунт залогинен.")


def human_activity():
    action = random.choice(["jump", "walk", "camera", "walk_jump"])
    if action in ("jump", "walk_jump"):
        pydirectinput.press("space")
        nap(random.uniform(0.3, 0.8))
    if action in ("walk", "walk_jump"):
        key = random.choice(["w", "a", "s", "d"])
        pydirectinput.keyDown(key)
        try:
            nap(random.uniform(0.2, 0.7))
        finally:
            pydirectinput.keyUp(key)
    if action == "camera":
        pydirectinput.moveRel(random.randint(-120, 120), random.randint(-20, 20), relative=True)


def anti_afk_loop(minutes):
    deadline = time.time() + minutes * 60 if minutes > 0 else None
    if deadline:
        log(f"Анти-АФК запущен. Таймер: {minutes:g} мин.")
    else:
        log("Анти-АФК запущен без таймера.")

    while True:
        if deadline and time.time() >= deadline:
            return True
        hwnd = roblox_hwnd()
        if not hwnd or not roblox_running():
            log("Roblox закрыт, останавливаюсь.")
            return False
        try:
            bring_to_front(hwnd)
            nap(0.5)
            human_activity()
            left = f"Осталось {max(deadline - time.time(), 0) / 60:.1f} мин" if deadline else "Работает без таймера"
            set_status(left)
            log(f"Активность отправлена. {left}")
        except Stopped:
            raise
        except Exception as e:
            log(f"Не вышло: {e}")

        end = time.time() + random.randint(AFK_MIN, AFK_MAX)
        while time.time() < end:
            if deadline and time.time() >= deadline:
                return True
            nap(1)


def close_terminal():
    ppid = os.getppid()
    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {ppid}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="cp866", errors="ignore",
    ).stdout
    name = ""
    for row in csv.reader(out.splitlines()):
        if row:
            name = row[0].lower()
            break
    if name in ("powershell.exe", "pwsh.exe", "cmd.exe"):
        subprocess.Popen(["taskkill", "/PID", str(ppid), "/T", "/F"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    return False


def finish_after_timer():
    log("Время вышло, программа останавливается.")
    if S["close_roblox"]:
        subprocess.run(["taskkill", "/IM", ROBLOX_PROCESS, "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("Roblox закрыт.")
    if S["close_all"]:
        for i in range(5, 0, -1):
            set_status(f"Закрытие через {i}...")
            log(f"Закрываю PowerShell и программу через {i}...")
            nap(1)
        close_terminal()
        ui_q.put(("quit",))


def run_job(calibrate_only):
    store = load_store()
    name, info = None, None

    if S["use_vpn"] or calibrate_only:
        name, info = resolve_app(S["app"], store)
        APP.clear()
        APP.update(info)
        start_vpn_app(name, info, store)

        prof = store["apps"].get(name, {})
        ready = "steps" in prof and prof.get("screen") == list(screen_size())
        if calibrate_only or not ready:
            if not ready and not calibrate_only:
                log("Для этого приложения клики ещё не настроены, начинаю настройку.")
            prof.update(calibrate(name))
            store["apps"][name] = prof
            store["settings"]["app"] = name
            save_store(store)
            if calibrate_only:
                log("Настройка сохранена.")
                return

        ui_call(root.withdraw)
        try:
            run_vpn(prof)
        finally:
            ui_call(root.deiconify)

    start_game()
    wait_for_roblox()
    if anti_afk_loop(S["minutes"]):
        finish_after_timer()
    else:
        set_status("Остановлено")


def job(calibrate_only):
    try:
        run_job(calibrate_only)
    except Stopped:
        log("Остановлено.")
        set_status("Остановлено")
    except Exception as e:
        log(f"Ошибка: {e}")
        set_status("Ошибка")
    finally:
        ui_q.put(("done",))


def build_gui():
    global root
    root = tk.Tk()
    root.title(APP_TITLE)
    try:
        root.iconbitmap(resource_path("icon.ico"))
    except Exception:
        pass
    root.geometry("500x690")
    root.resizable(False, False)

    BG, FG, MUTED, ACC, CARD = "#101010", "#e8e8e8", "#8a8a8a", "#b8e04a", "#1b1b1b"
    root.configure(bg=BG)
    root.option_add("*TCombobox*Listbox.background", CARD)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACC)
    root.option_add("*TCombobox*Listbox.selectForeground", "#101010")

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=FG, font=("Segoe UI", 10))
    st.configure("TLabel", background=BG, foreground=FG)
    st.configure("Q.TLabel", background=BG, foreground=ACC, font=("Segoe UI", 10, "bold"))
    st.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
    st.configure("Status.TLabel", background=BG, foreground=ACC, font=("Segoe UI", 10, "bold"))
    st.configure("TCheckbutton", background=BG, foreground=FG)
    st.map("TCheckbutton", background=[("active", BG)], foreground=[("active", ACC)])
    for w in ("TCombobox", "TEntry", "TSpinbox"):
        st.configure(w, fieldbackground=CARD, background=CARD, foreground=FG, insertcolor=FG,
                     bordercolor="#333", lightcolor=CARD, darkcolor=CARD, arrowcolor=ACC, padding=5)
    st.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
    st.configure("TButton", background="#2a2a2a", foreground=FG, padding=9, bordercolor="#333", relief="flat")
    st.map("TButton", background=[("active", "#383838"), ("disabled", "#1a1a1a")],
           foreground=[("disabled", "#666")])
    st.configure("Accent.TButton", background=ACC, foreground="#101010", font=("Segoe UI", 10, "bold"))
    st.map("Accent.TButton", background=[("active", "#cdf06a"), ("disabled", "#3a3f2a")],
           foreground=[("disabled", "#777")])

    store = load_store()
    cfg = store["settings"]
    customs = [k for k, v in store["apps"].items() if "custom" in v and k not in KNOWN_APPS]

    v_app = tk.StringVar(value=cfg["app"])
    v_server = tk.StringVar(value=cfg["server"])
    v_place = tk.StringVar(value=cfg["place"])
    v_min = tk.StringVar(value=str(cfg["minutes"]))
    v_vpn = tk.BooleanVar(value=cfg["use_vpn"])
    v_check = tk.BooleanVar(value=cfg["check_state"])
    v_croblox = tk.BooleanVar(value=cfg["close_roblox"])
    v_call = tk.BooleanVar(value=cfg["close_all"])
    v_status = tk.StringVar(value="Готов к запуску")

    frm = ttk.Frame(root, padding=(22, 18, 22, 12))
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(0, weight=1)

    r = 0
    ttk.Label(frm, text="Region Helper", font=("Segoe UI", 16, "bold"), foreground=ACC).grid(
        row=r, column=0, sticky="w")
    r += 1
    ttk.Label(frm, text="VPN → Roblox → игра → анти-АФК → таймер", style="Muted.TLabel").grid(
        row=r, column=0, sticky="w", pady=(0, 12))

    def question(text, widget_factory, hint=None):
        nonlocal r
        r += 1
        ttk.Label(frm, text=text, style="Q.TLabel").grid(row=r, column=0, sticky="w", pady=(6, 3))
        r += 1
        w = widget_factory()
        w.grid(row=r, column=0, sticky="ew")
        if hint:
            r += 1
            ttk.Label(frm, text=hint, style="Muted.TLabel").grid(row=r, column=0, sticky="w", pady=(2, 0))
        return w

    question("Какое VPN-приложение вы используете?",
             lambda: ttk.Combobox(frm, textvariable=v_app, values=list(KNOWN_APPS) + customs + [OTHER],
                                  state="readonly"))
    question("Какой сервер нужен?", lambda: ttk.Entry(frm, textvariable=v_server),
             "Название только для подсказок. Сам сервер выбирается кликом при настройке.")
    question("В какую игру зайти? (ID плейса)", lambda: ttk.Entry(frm, textvariable=v_place),
             "142823291 = Murder Mystery 2. ID виден в ссылке на страницу игры.")
    question("Сколько минут работать?",
             lambda: ttk.Spinbox(frm, from_=0, to=1440, textvariable=v_min, width=8),
             "0 = без ограничения. Отсчёт начинается после входа в игру.")

    r += 1
    opts = ttk.Frame(frm)
    opts.grid(row=r, column=0, sticky="w", pady=(12, 0))
    ttk.Checkbutton(opts, text="Включать VPN", variable=v_vpn).pack(anchor="w")
    ttk.Checkbutton(opts, text="Не нажимать «подключить», если VPN уже включён",
                    variable=v_check).pack(anchor="w")
    ttk.Checkbutton(opts, text="Закрыть Roblox, когда выйдет время", variable=v_croblox).pack(anchor="w")
    ttk.Checkbutton(opts, text="Закрыть программу и PowerShell, когда выйдет время",
                    variable=v_call).pack(anchor="w")

    r += 1
    btns = ttk.Frame(frm)
    btns.grid(row=r, column=0, sticky="ew", pady=(14, 8))
    btns.columnconfigure((0, 1, 2), weight=1, uniform="b")
    b_cal = ttk.Button(btns, text="Настроить клики")
    b_start = ttk.Button(btns, text="Запустить", style="Accent.TButton")
    b_stop = ttk.Button(btns, text="Стоп", state="disabled")
    b_cal.grid(row=0, column=0, sticky="ew", padx=(0, 4))
    b_start.grid(row=0, column=1, sticky="ew", padx=4)
    b_stop.grid(row=0, column=2, sticky="ew", padx=(4, 0))

    r += 1
    ttk.Label(frm, textvariable=v_status, style="Status.TLabel").grid(row=r, column=0, sticky="w")

    r += 1
    box = tk.Text(frm, height=9, bg=CARD, fg=FG, relief="flat", wrap="word", state="disabled",
                  font=("Consolas", 9), insertbackground=FG, padx=8, pady=6)
    box.grid(row=r, column=0, sticky="nsew", pady=(6, 0))
    frm.rowconfigure(r, weight=1)

    def append_log(msg):
        box.configure(state="normal")
        box.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        box.see("end")
        box.configure(state="disabled")

    def set_running(running):
        b_start.configure(state="disabled" if running else "normal")
        b_cal.configure(state="disabled" if running else "normal")
        b_stop.configure(state="normal" if running else "disabled")

    def collect():
        place = v_place.get().strip()
        if not place.isdigit():
            messagebox.showerror(APP_TITLE, "ID плейса должен состоять только из цифр.")
            return None
        try:
            minutes = max(float(v_min.get().replace(",", ".")), 0)
        except ValueError:
            messagebox.showerror(APP_TITLE, "Количество минут должно быть числом.")
            return None
        return {
            "app": v_app.get(), "server": v_server.get().strip() or "Amsterdam", "place": place,
            "minutes": minutes, "use_vpn": v_vpn.get(), "check_state": v_check.get(),
            "close_roblox": v_croblox.get(), "close_all": v_call.get(),
        }

    def start(calibrate_only):
        s = collect()
        if not s:
            return
        store2 = load_store()
        saved = dict(s)
        saved["minutes"] = str(s["minutes"]).rstrip("0").rstrip(".") if s["minutes"] else "0"
        if s["app"] != OTHER:
            store2["settings"].update(saved)
        else:
            store2["settings"].update({k: v for k, v in saved.items() if k != "app"})
        save_store(store2)
        S.clear()
        S.update(s)
        stop_event.clear()
        set_running(True)
        v_status.set("Настройка..." if calibrate_only else "Работаю...")
        threading.Thread(target=job, args=(calibrate_only,), daemon=True).start()

    def stop():
        stop_event.set()
        append_log("Останавливаю...")

    def on_close():
        stop_event.set()
        root.destroy()

    b_start.configure(command=lambda: start(False))
    b_cal.configure(command=lambda: start(True))
    b_stop.configure(command=stop)
    root.protocol("WM_DELETE_WINDOW", on_close)

    def poll():
        try:
            while True:
                item = ui_q.get_nowait()
                kind = item[0]
                if kind == "log":
                    append_log(item[1])
                elif kind == "status":
                    v_status.set(item[1])
                elif kind == "call":
                    _, fn, holder, ev = item
                    try:
                        holder["v"] = fn()
                    except Exception as e:
                        holder["e"] = e
                    finally:
                        ev.set()
                elif kind == "done":
                    set_running(False)
                    if v_status.get() in ("Работаю...", "Настройка..."):
                        v_status.set("Готов к запуску")
                elif kind == "quit":
                    root.destroy()
                    return
        except queue.Empty:
            pass
        root.after(60, poll)

    poll()
    return root


if __name__ == "__main__":
    build_gui().mainloop()
