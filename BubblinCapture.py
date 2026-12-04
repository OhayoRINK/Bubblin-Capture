from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
from datetime import datetime
import io
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, font as tkfont, messagebox, ttk
from typing import Dict, List, Optional, Tuple

import keyboard
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from PIL import Image, ImageDraw, ImageEnhance, ImageGrab, ImageTk
import pystray

from bubblin_course_modules import (
    CaptureHistoryDB,
    analyze_rgb_array,
    apply_named_effect,
    build_analytics_figure,
    extract_text_from_pil,
    format_hotkey_display,
    get_app_data_dir,
    get_effect_list,
    get_resource_dir,
    is_ocr_available,
    numpy_block_mosaic,
    sanitize_prefix,
    validate_hotkey_expr,
)
from bubblin_tk_studio import open_studio_toplevel


def setup_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


setup_dpi_awareness()

RESOURCE_DIR = get_resource_dir()
APP_DATA_DIR = get_app_data_dir()

DEFAULT_SETTINGS: Dict[str, object] = {
    "hotkey": "ctrl+alt+c",
    "recent_hotkey": "ctrl+f2",
    "ocr_hotkey": "ctrl+alt+t",
    "save_dir": "~/Desktop",
    "file_prefix": "screenshot",
    "file_format": "png",
    "name_format": "timestamp",
    "auto_copy": True,
    "auto_border": False,
    "right_click_action": "save",
    "show_notice": True,
    "icon_path": "BubblinCapture.ico",
}

UI_FONT_FAMILY = "맑은 고딕"
UI_FONT_BOLD_FAMILY = "맑은 고딕"


def load_ui_fonts(root: Optional[tk.Misc] = None) -> Tuple[str, str]:
    global UI_FONT_FAMILY, UI_FONT_BOLD_FAMILY

    if root is not None:
        try:
            available = set(tkfont.families(root))
            for cand in ("맑은 고딕", "Malgun Gothic", "Segoe UI"):
                if cand in available:
                    UI_FONT_FAMILY = cand
                    UI_FONT_BOLD_FAMILY = cand
                    break
        except Exception:
            pass

    return UI_FONT_FAMILY, UI_FONT_BOLD_FAMILY


def make_font(size: int = 10, bold: bool = False) -> Tuple[str, int, str]:
    fam = UI_FONT_BOLD_FAMILY if bold else UI_FONT_FAMILY
    return (fam, size, "bold" if bold else "normal")


def fmt_geom(w: int, h: int, x: int, y: int) -> str:
    return f"{int(w)}x{int(h)}+{int(x)}+{int(y)}"


def fmt_pos(x: int, y: int) -> str:
    return f"+{int(x)}+{int(y)}"


_WINDOW_ICON_PHOTO: Optional[ImageTk.PhotoImage] = None


def apply_window_icon(win: tk.Misc) -> None:
    global _WINDOW_ICON_PHOTO
    ico_path = os.path.join(RESOURCE_DIR, "BubblinCapture.ico")
    if os.path.isfile(ico_path):
        try:
            win.iconbitmap(ico_path)
        except Exception:
            pass
    if _WINDOW_ICON_PHOTO is None:
        png_path = os.path.join(RESOURCE_DIR, "new icon.png")
        for cand in (png_path, ico_path):
            if os.path.isfile(cand):
                try:
                    pil_ico = Image.open(cand).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                    _WINDOW_ICON_PHOTO = ImageTk.PhotoImage(pil_ico)
                    break
                except Exception:
                    pass
    if _WINDOW_ICON_PHOTO is not None:
        try:
            win.iconphoto(False, _WINDOW_ICON_PHOTO)
        except Exception:
            pass


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _Win32Api:
    SPI_GETMOUSESPEED = 0x0070
    SPI_SETMOUSESPEED = 0x0071
    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79
    GA_ROOT = 2
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    GMEM_MOVEABLE = 0x0002
    CF_DIB = 8

    def __init__(self) -> None:
        self.available = sys.platform == "win32"
        if not self.available:
            return
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        kernel32 = ctypes.windll.kernel32

        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int

        user32.SystemParametersInfoW.argtypes = [
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
            wintypes.UINT,
        ]
        user32.SystemParametersInfoW.restype = wintypes.BOOL

        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL

        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND

        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND

        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL

        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int

        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int

        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL

        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long

        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long

        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short

        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.HRESULT

        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p

        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL

        self._user32 = user32
        self._dwmapi = dwmapi
        self._kernel32 = kernel32


_WIN32 = _Win32Api()


class Win32Helper:

    @staticmethod
    def get_virtual_screen_rect() -> Tuple[int, int, int, int]:
        if _WIN32.available:
            u = _WIN32._user32
            x = u.GetSystemMetrics(_WIN32.SM_XVIRTUALSCREEN)
            y = u.GetSystemMetrics(_WIN32.SM_YVIRTUALSCREEN)
            w = u.GetSystemMetrics(_WIN32.SM_CXVIRTUALSCREEN)
            h = u.GetSystemMetrics(_WIN32.SM_CYVIRTUALSCREEN)
            if w > 0 and h > 0:
                return (x, y, w, h)
        return (0, 0, 1920, 1080)

    @staticmethod
    def get_monitors() -> List[Dict[str, Tuple[int, int, int, int]]]:
        monitors: List[Dict[str, Tuple[int, int, int, int]]] = []
        if _WIN32.available:
            enum_proc_type = ctypes.WINFUNCTYPE(
                wintypes.BOOL,
                wintypes.HMONITOR,
                wintypes.HDC,
                ctypes.POINTER(wintypes.RECT),
                wintypes.LPARAM,
            )

            def _cb(hmon, _hdc, _rect, _lparam) -> bool:
                info = _MONITORINFO()
                info.cbSize = ctypes.sizeof(_MONITORINFO)
                if _WIN32._user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                    rm = info.rcMonitor
                    rw = info.rcWork
                    monitors.append(
                        {
                            "monitor": (rm.left, rm.top, rm.right - rm.left, rm.bottom - rm.top),
                            "work": (rw.left, rw.top, rw.right - rw.left, rw.bottom - rw.top),
                        }
                    )
                return True

            cb = enum_proc_type(_cb)
            _WIN32._user32.EnumDisplayMonitors(0, None, cb, 0)
        if not monitors:
            vx, vy, vw, vh = Win32Helper.get_virtual_screen_rect()
            monitors.append({"monitor": (vx, vy, vw, vh), "work": (vx, vy, vw, vh)})
        return monitors

    @staticmethod
    def get_monitor_at(px: int, py: int) -> Dict[str, Tuple[int, int, int, int]]:
        for m in Win32Helper.get_monitors():
            mx, my, mw, mh = m["monitor"]
            if mx <= px < mx + mw and my <= py < my + mh:
                return m
        return Win32Helper.get_monitors()[0]

    @staticmethod
    def get_mouse_speed() -> int:
        if not _WIN32.available:
            return 10
        speed = ctypes.c_int(10)
        _WIN32._user32.SystemParametersInfoW(
            _WIN32.SPI_GETMOUSESPEED, 0, ctypes.byref(speed), 0
        )
        return max(1, min(20, speed.value))

    @staticmethod
    def set_mouse_speed(speed: int) -> bool:
        if not _WIN32.available:
            return False
        clamped = max(1, min(20, int(speed)))
        return bool(
            _WIN32._user32.SystemParametersInfoW(
                _WIN32.SPI_SETMOUSESPEED, 0, ctypes.c_void_p(clamped), 0
            )
        )

    @staticmethod
    def get_cursor_pos() -> Tuple[int, int]:
        if _WIN32.available:
            pt = wintypes.POINT()
            if _WIN32._user32.GetCursorPos(ctypes.byref(pt)):
                return (int(pt.x), int(pt.y))
        return (0, 0)

    @staticmethod
    def get_pressed_modifiers(tk_state: int = 0) -> List[str]:
        mods: List[str] = []
        if _WIN32.available:
            gk = _WIN32._user32.GetAsyncKeyState
            if gk(0x11) & 0x8000:
                mods.append("ctrl")
            if gk(0x12) & 0x8000:
                mods.append("alt")
            if gk(0x10) & 0x8000:
                mods.append("shift")
            if (gk(0x5B) & 0x8000) or (gk(0x5C) & 0x8000):
                mods.append("win")
        if not mods and tk_state:
            if tk_state & 0x0004:
                mods.append("ctrl")
            if tk_state & 0x20000 or tk_state & 0x0008:
                mods.append("alt")
            if tk_state & 0x0001:
                mods.append("shift")
        return mods

    @staticmethod
    def expand_exclude_hwnds(widget: tk.Misc) -> Tuple[int, ...]:
        hwnd = int(widget.winfo_id())
        if _WIN32.available:
            root_hwnd = int(_WIN32._user32.GetAncestor(hwnd, _WIN32.GA_ROOT) or hwnd)
            return tuple({hwnd, root_hwnd})
        return (hwnd,)

    @staticmethod
    def _get_window_title(hwnd: int) -> str:
        length = _WIN32._user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _WIN32._user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    @staticmethod
    def get_window_rect_at_cursor(
        exclude_hwnds: Tuple[int, ...] = ()
    ) -> Optional[Tuple[int, int, int, int]]:
        if not _WIN32.available:
            return None
        u = _WIN32._user32
        pt = wintypes.POINT()
        if not u.GetCursorPos(ctypes.byref(pt)):
            return None

        hwnd = u.WindowFromPoint(pt)
        restored_styles: List[Tuple[int, int]] = []
        while hwnd:
            root_cand = u.GetAncestor(hwnd, _WIN32.GA_ROOT) or hwnd
            if hwnd not in exclude_hwnds and root_cand not in exclude_hwnds:
                break
            target_ex = root_cand if root_cand in exclude_hwnds else hwnd
            old_style = u.GetWindowLongW(target_ex, _WIN32.GWL_EXSTYLE)
            restored_styles.append((target_ex, old_style))
            u.SetWindowLongW(
                target_ex,
                _WIN32.GWL_EXSTYLE,
                old_style | _WIN32.WS_EX_LAYERED | _WIN32.WS_EX_TRANSPARENT,
            )
            next_hwnd = u.WindowFromPoint(pt)
            if next_hwnd == hwnd:
                hwnd = 0
                break
            hwnd = next_hwnd

        for ex_hwnd, old_style in reversed(restored_styles):
            u.SetWindowLongW(ex_hwnd, _WIN32.GWL_EXSTYLE, old_style)

        if not hwnd:
            return None

        root_hwnd = u.GetAncestor(hwnd, _WIN32.GA_ROOT) or hwnd
        if not u.IsWindowVisible(root_hwnd):
            return None

        title = Win32Helper._get_window_title(root_hwnd)
        if not title or title == "Program Manager":
            return None

        rect = wintypes.RECT()
        hr = _WIN32._dwmapi.DwmGetWindowAttribute(
            root_hwnd,
            _WIN32.DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr != 0 and not u.GetWindowRect(root_hwnd, ctypes.byref(rect)):
            return None

        rx, ry = int(rect.left), int(rect.top)
        rw, rh = max(0, int(rect.right - rect.left)), max(0, int(rect.bottom - rect.top))
        if rw <= 1 or rh <= 1:
            return None

        vx, vy, vw, vh = Win32Helper.get_virtual_screen_rect()
        x1 = max(vx, rx)
        y1 = max(vy, ry)
        x2 = min(vx + vw, rx + rw)
        y2 = min(vy + vh, ry + rh)
        if x2 - x1 <= 1 or y2 - y1 <= 1:
            return None

        mon_work = Win32Helper.get_monitor_at(pt.x, pt.y)["work"]
        ax, ay, aw, ah = mon_work
        if rx < ax and (rx + rw) > (ax + aw) and ry < ay and (ry + rh) > (ay + ah):
            return mon_work
        return (x1, y1, x2 - x1, y2 - y1)

    @staticmethod
    def grab_virtual_screen() -> Tuple[Image.Image, Tuple[int, int, int, int]]:
        vrect = Win32Helper.get_virtual_screen_rect()
        try:
            pil_img = ImageGrab.grab(all_screens=True).convert("RGBA")
            if pil_img.size[0] > 0 and pil_img.size[1] > 0:
                return pil_img, vrect
        except Exception:
            pass
        return Image.new("RGBA", (vrect[2], vrect[3]), (0, 0, 0, 255)), vrect

    @staticmethod
    def grab_rect(x: int, y: int, w: int, h: int) -> Optional[Image.Image]:
        if w <= 0 or h <= 0:
            return None
        try:
            return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGBA")
        except Exception:
            return None

    @staticmethod
    def copy_pil_to_clipboard(pil_img: Image.Image) -> bool:
        if not _WIN32.available or pil_img is None:
            return False

        buf = io.BytesIO()
        pil_img.convert("RGB").save(buf, format="BMP")
        dib_data = buf.getvalue()[14:]
        buf.close()

        u = _WIN32._user32
        k = _WIN32._kernel32
        opened = False
        for _ in range(4):
            if u.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.02)
        if not opened:
            return False

        hglobal = None
        try:
            u.EmptyClipboard()
            hglobal = k.GlobalAlloc(_WIN32.GMEM_MOVEABLE, len(dib_data))
            if not hglobal:
                return False
            ptr = k.GlobalLock(hglobal)
            if not ptr:
                k.GlobalFree(hglobal)
                return False
            try:
                ctypes.memmove(ptr, dib_data, len(dib_data))
            finally:
                k.GlobalUnlock(hglobal)

            res = u.SetClipboardData(_WIN32.CF_DIB, hglobal)
            if not res:
                k.GlobalFree(hglobal)
                return False
            hglobal = None
            return True
        finally:
            u.CloseClipboard()


class ImageSaver:

    IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp")

    @staticmethod
    def resolve_save_dir(raw_path: str) -> str:
        expanded = os.path.expanduser((raw_path or "~/Desktop").strip())
        if os.path.splitext(expanded)[1].lower() in ImageSaver.IMAGE_EXTENSIONS:
            expanded = os.path.dirname(expanded) or os.path.expanduser("~/Desktop")
        os.makedirs(expanded, exist_ok=True)
        return expanded

    @staticmethod
    def copy_to_clipboard(pil_img: Image.Image) -> bool:
        return Win32Helper.copy_pil_to_clipboard(pil_img)

    @staticmethod
    def apply_border_if_needed(
        pil_img: Image.Image, settings: Dict[str, object]
    ) -> Image.Image:
        if not settings.get("auto_border", False):
            return pil_img
        out = pil_img.convert("RGBA").copy()
        draw = ImageDraw.Draw(out)
        w, h = out.size
        draw.rectangle([0, 0, w - 1, h - 1], outline="#808080", width=1)
        return out

    @staticmethod
    def save(pil_img: Image.Image, settings: Dict[str, object]) -> str:
        save_dir = ImageSaver.resolve_save_dir(str(settings.get("save_dir", "~/Desktop")))
        fmt = str(settings.get("file_format", "png")).lower().lstrip(".")
        if fmt not in ("png", "jpg", "bmp"):
            fmt = "png"

        prefix = sanitize_prefix(str(settings.get("file_prefix", "screenshot")))
        name_format = str(settings.get("name_format", "timestamp")).lower()
        if name_format == "numeric":
            idx = 1
            while os.path.exists(os.path.join(save_dir, f"{prefix}_{idx}.{fmt}")):
                idx += 1
            filename = f"{prefix}_{idx}.{fmt}"
        else:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            filename = f"{prefix}_{stamp}.{fmt}"

        full_path = os.path.join(save_dir, filename)
        out_img = ImageSaver.apply_border_if_needed(pil_img, settings)
        if fmt in ("jpg", "bmp"):
            out_img = out_img.convert("RGB")
        out_img.save(full_path)
        return full_path

    @staticmethod
    def save_as(
        parent: tk.Misc, pil_img: Image.Image, settings: Dict[str, object]
    ) -> Optional[str]:
        save_dir = ImageSaver.resolve_save_dir(str(settings.get("save_dir", "~/Desktop")))
        prefix = sanitize_prefix(str(settings.get("file_prefix", "screenshot")))
        default_name = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        file_path = filedialog.asksaveasfilename(
            parent=parent,
            title="Bubblin' Capture - 다른 이름으로 저장",
            initialdir=save_dir,
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("JPG", "*.jpg"), ("BMP", "*.bmp")],
        )
        if not file_path:
            return None

        out_img = ImageSaver.apply_border_if_needed(pil_img, settings)
        ext = os.path.splitext(file_path)[1].lower().lstrip(".")
        if ext in ("jpg", "jpeg", "bmp"):
            out_img = out_img.convert("RGB")
        out_img.save(file_path)
        return file_path


class AnalyticsWindow(tk.Toplevel):

    def __init__(
        self,
        master: tk.Misc,
        db: CaptureHistoryDB,
        target_pil: Optional[Image.Image] = None,
    ) -> None:
        super().__init__(master)
        self.db = db
        self.target_pil = target_pil.copy() if target_pil is not None else None
        self.title("Bubblin' Capture 캡처 통계 및 RGB 분석 (SQLite·Pandas·Matplotlib)")
        self.geometry("1060x700")
        self.configure(bg="#F8FAFC")
        apply_window_icon(self)

        self.canvas_widget: Optional[tk.Widget] = None
        self._init_ui()
        self.refresh_view()

    def _init_ui(self) -> None:
        self.summary_var = tk.StringVar(value="")
        summary_lbl = tk.Label(
            self,
            textvariable=self.summary_var,
            font=make_font(10, bold=True),
            bg="#FFFFFF",
            fg="#0F172A",
            relief=tk.SOLID,
            bd=1,
            padx=12,
            pady=8,
            anchor=tk.W,
        )
        summary_lbl.pack(fill=tk.X, padx=12, pady=(10, 6))

        self.chart_frame = tk.Frame(self, bg="#FFFFFF", bd=1, relief=tk.SOLID)
        self.chart_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)

        table_frame = tk.Frame(self, bg="#FFFFFF", bd=1, relief=tk.SOLID)
        table_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)

        cols = ("id", "created_at", "mode", "action", "resolution", "effect", "rgb")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=7)
        headers = {
            "id": ("ID", 50),
            "created_at": ("캡처 시각", 150),
            "mode": ("캡처 모드", 105),
            "action": ("동작", 105),
            "resolution": ("해상도", 115),
            "effect": ("적용 필터", 115),
            "rgb": ("평균 RGB (R, G, B)", 165),
        }
        for key, (label, width) in headers.items():
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor=tk.CENTER)

        scroll_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll_y.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)

        btn_bar = tk.Frame(self, bg="#F8FAFC")
        btn_bar.pack(fill=tk.X, padx=12, pady=(2, 10))

        tk.Button(
            btn_bar, text="통계 새로고침", command=self.refresh_view, font=make_font(9), padx=10
        ).pack(side=tk.LEFT, padx=3)
        tk.Button(
            btn_bar,
            text="CSV로 내보내기",
            command=self._export_csv,
            bg="#0284C7",
            fg="#FFFFFF",
            font=make_font(9, bold=True),
            padx=12,
        ).pack(side=tk.LEFT, padx=3)
        tk.Button(
            btn_bar,
            text="이력 초기화",
            command=self._clear_history,
            bg="#F43F5E",
            fg="#FFFFFF",
            font=make_font(9, bold=True),
            padx=10,
        ).pack(side=tk.LEFT, padx=3)
        tk.Button(
            btn_bar, text="닫기", command=self.destroy, font=make_font(9), padx=14
        ).pack(side=tk.RIGHT, padx=3)

    def refresh_view(self) -> None:
        df = self.db.get_dataframe()
        records = self.db.get_recent_records(limit=30)

        total_count = len(df)
        top_mode = str(df["mode"].mode().iloc[0]) if total_count > 0 else "-"
        avg_res = (
            f"{int(df['width'].mean())} x {int(df['height'].mean())} px"
            if total_count > 0
            else "-"
        )
        if self.target_pil is not None:
            rgb = analyze_rgb_array(self.target_pil)
            img_info = (
                f"선택 이미지: {rgb['width']}x{rgb['height']} | "
                f"평균 RGB({rgb['mean_r']}, {rgb['mean_g']}, {rgb['mean_b']})"
            )
        else:
            img_info = "선택 이미지 없음 (최근 DB 통계만 표시)"

        self.summary_var.set(
            f"총 캡처: {total_count}회   |   최다 모드: {top_mode}   |   "
            f"평균 크기: {avg_res}   |   {img_info}"
        )

        if self.canvas_widget is not None:
            self.canvas_widget.destroy()
            self.canvas_widget = None

        fig = build_analytics_figure(df, self.target_pil)
        fig_canvas = FigureCanvasTkAgg(fig, master=self.chart_frame)
        fig_canvas.draw()
        self.canvas_widget = fig_canvas.get_tk_widget()
        self.canvas_widget.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for rec in records:
            self.tree.insert(
                "",
                tk.END,
                values=(
                    rec["id"],
                    rec["created_at"],
                    rec["mode"],
                    rec["action"],
                    f"{rec['width']} x {rec['height']}",
                    rec["effect"],
                    f"({rec['mean_r']}, {rec['mean_g']}, {rec['mean_b']})",
                ),
            )

    def _export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="캡처 이력 CSV 저장",
            initialdir=APP_DATA_DIR,
            initialfile="bubblin_capture_history.csv",
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv")],
        )
        if not path:
            return
        try:
            saved = self.db.export_to_csv(path)
            messagebox.showinfo("CSV 내보내기 완료", f"저장됨:\n{saved}", parent=self)
        except Exception as exc:
            messagebox.showwarning("내보내기 오류", str(exc), parent=self)

    def _clear_history(self) -> None:
        if messagebox.askyesno(
            "이력 초기화", "SQLite에 저장된 모든 캡처 기록을 삭제하시겠습니까?", parent=self
        ):
            self.db.clear_all()
            self.refresh_view()


class OcrResultWindow(tk.Toplevel):

    def __init__(
        self,
        master: tk.Misc,
        app_controller: "ScreenshotApp",
        text: str,
    ) -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.title("Bubblin' Capture — 글자 추출(OCR) 결과")
        self.geometry("560x380")
        self.minsize(420, 260)
        self.configure(bg="#F8FAFC")
        self.attributes("-topmost", True)
        apply_window_icon(self)

        line_cnt = len(text.splitlines()) if text else 0
        hdr = tk.Frame(self, bg="#0F172A", padx=12, pady=8)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="글자 추출(OCR) 완료",
            bg="#0F172A",
            fg="#34D399",
            font=make_font(11, bold=True),
        ).pack(side=tk.LEFT)
        self.status_var = tk.StringVar(
            value=f"{len(text)}자 · {line_cnt}줄  |  클립보드 자동 복사됨"
        )
        tk.Label(
            hdr,
            textvariable=self.status_var,
            bg="#0F172A",
            fg="#CBD5E1",
            font=make_font(9),
        ).pack(side=tk.RIGHT)

        body = tk.Frame(self, bg="#F8FAFC", padx=10, pady=10)
        body.pack(fill=tk.BOTH, expand=True)

        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL)
        self.text_box = tk.Text(
            body,
            wrap=tk.WORD,
            font=make_font(10),
            bg="#FFFFFF",
            fg="#0F172A",
            relief=tk.SOLID,
            bd=1,
            padx=8,
            pady=8,
            undo=True,
            yscrollcommand=scroll.set,
        )
        scroll.configure(command=self.text_box.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.text_box.insert("1.0", text)

        btn_bar = tk.Frame(self, bg="#E2E8F0", padx=10, pady=8)
        btn_bar.pack(fill=tk.X)
        tk.Button(
            btn_bar,
            text="전체 복사",
            command=self._copy_all,
            bg="#0D9488",
            fg="#FFFFFF",
            font=make_font(9, bold=True),
            padx=12,
            pady=5,
            bd=0,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(
            btn_bar,
            text="TXT 파일 저장",
            command=self._save_txt,
            bg="#0284C7",
            fg="#FFFFFF",
            font=make_font(9, bold=True),
            padx=12,
            pady=5,
            bd=0,
            cursor="hand2",
        ).pack(side=tk.LEFT)
        tk.Button(
            btn_bar,
            text="닫기 (ESC)",
            command=self.destroy,
            bg="#475569",
            fg="#FFFFFF",
            font=make_font(9),
            padx=12,
            pady=5,
            bd=0,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.bind("<Escape>", lambda _e: self.destroy())
        self.lift()
        self.focus_force()

    def _get_current_text(self) -> str:
        return self.text_box.get("1.0", "end-1c")

    def _copy_all(self) -> None:
        txt = self._get_current_text()
        self.app_controller.copy_text_to_clipboard(txt)
        self.status_var.set(f"{len(txt)}자  |  클립보드에 다시 복사됨")

    def _save_txt(self) -> None:
        save_dir = ImageSaver.resolve_save_dir(str(self.app_controller.settings.get("save_dir", "~/Desktop")))
        default_name = f"ocr_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            parent=self,
            title="추출된 텍스트 저장",
            initialdir=save_dir,
            initialfile=default_name,
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fp:
                fp.write(self._get_current_text())
            self.status_var.set(f"저장됨: {os.path.basename(path)}")
        except Exception as exc:
            messagebox.showwarning("저장 오류", str(exc), parent=self)


class QuickBarWindow(tk.Toplevel):

    ZONE_NONE = 0
    ZONE_CLOSE = 1
    ZONE_SAVE = 2
    ZONE_SAVE_AS = 3

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#CBD5E1")
        self._current_hover = self.ZONE_NONE

        container = tk.Frame(self, bg="#FFFFFF", padx=6, pady=6)
        container.pack(padx=1, pady=1)

        self.zones: Dict[int, tk.Label] = {}
        for zid, label_text in (
            (self.ZONE_CLOSE, "삭제"),
            (self.ZONE_SAVE, "저장"),
            (self.ZONE_SAVE_AS, "다른 이름"),
        ):
            lbl = tk.Label(
                container,
                text=label_text,
                width=9,
                height=2,
                font=make_font(10, bold=True),
                bg="#F8FAFC",
                fg="#1E293B",
                relief=tk.SOLID,
                bd=1,
            )
            lbl.pack(side=tk.LEFT, padx=4)
            self.zones[zid] = lbl

        self.withdraw()

    def show_at_top_center(self, gx: int, gy: int) -> None:
        mon = Win32Helper.get_monitor_at(gx, gy)["monitor"]
        mx, my, mw, _ = mon
        self.update_idletasks()
        w = max(260, self.winfo_reqwidth())
        h = max(56, self.winfo_reqheight())
        x = mx + (mw - w) // 2
        y = my + 12
        self.geometry(fmt_geom(w, h, x, y))
        self.attributes("-alpha", 0.96)
        self.deiconify()
        self.lift()
        self.update_idletasks()

    def hit_test(self, gx: int, gy: int) -> int:
        if not self.winfo_viewable():
            return self.ZONE_NONE
        for zid, widget in self.zones.items():
            wx = widget.winfo_rootx()
            wy = widget.winfo_rooty()
            ww = widget.winfo_width()
            wh = widget.winfo_height()
            if wx <= gx <= wx + ww and wy <= gy <= wy + wh:
                return zid
        return self.ZONE_NONE

    def set_hover(self, zone_id: int) -> None:
        if zone_id == self._current_hover:
            return
        self._current_hover = zone_id
        for zid, widget in self.zones.items():
            if zid == zone_id:
                bg = "#FEE2E2" if zid == self.ZONE_CLOSE else "#CCFBF1"
                fg = "#991B1B" if zid == self.ZONE_CLOSE else "#0F766E"
                widget.configure(bg=bg, fg=fg, bd=2)
            else:
                widget.configure(bg="#F8FAFC", fg="#1E293B", bd=1)


class PinActionBar(tk.Toplevel):

    def __init__(self, floating: "FloatingImageWindow") -> None:
        super().__init__(floating)
        self.floating = floating
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#334155")

        bar = tk.Frame(self, bg="#0F172A", padx=4, pady=3)
        bar.pack(padx=1, pady=1)

        btns = [
            ("편집", "#0284C7", "#0369A1", "#FFFFFF", self.floating.start_editing),
            (
                "모자이크",
                "#0369A1",
                "#075985",
                "#FFFFFF",
                lambda: self.floating.start_editing(EditBarWindow.MODE_MOSAIC),
            ),
        ]
        if is_ocr_available():
            btns.append(
                (
                    "OCR",
                    "#0D9488",
                    "#0F766E",
                    "#FFFFFF",
                    lambda: self.floating.app_controller.handle_ocr_pil(
                        self.floating.merged_pil(), open_dialog=True
                    ),
                )
            )
        btns.extend(
            [
                ("복사", "#1E293B", "#334155", "#E2E8F0", self.floating._on_copy_shortcut),
                ("저장", "#1E293B", "#334155", "#E2E8F0", self.floating._quick_save_and_close),
                ("갤러리", "#D97706", "#B45309", "#FFFFFF", self.floating.app_controller.show_session_gallery),
                ("✕", "#F43F5E", "#E11D48", "#FFFFFF", self.floating.close_window),
            ]
        )
        for idx, (text, bg, hover_bg, fg, cmd) in enumerate(btns):
            b = tk.Button(
                bar,
                text=text,
                command=cmd,
                bg=bg,
                fg=fg,
                activebackground=hover_bg,
                activeforeground=fg,
                font=make_font(8, bold=True),
                bd=0,
                padx=6,
                pady=2,
                cursor="hand2",
            )
            b.bind("<Enter>", lambda _e, btn=b, hb=hover_bg: btn.configure(bg=hb))
            b.bind("<Leave>", lambda _e, btn=b, ob=bg: btn.configure(bg=ob))
            b.pack(side=tk.LEFT, padx=(0 if idx == 0 else 3, 0))

    def position_near(self, tx: int, ty: int, tw: int, th: int) -> None:
        if not self.winfo_exists():
            return
        self.update_idletasks()
        bw = self.winfo_reqwidth()
        bh = self.winfo_reqheight()
        mon = Win32Helper.get_monitor_at(tx + tw // 2, ty + th // 2)["work"]
        ax, ay, aw, ah = mon
        x = max(ax + 6, min(tx + tw // 2 - bw // 2, ax + aw - bw - 6))
        y = ty + th + 6
        if y + bh > ay + ah - 6:
            y = max(ay + 6, ty - bh - 6)
        self.geometry(fmt_geom(bw, bh, x, y))


class EditBarWindow(tk.Toplevel):

    MODE_PEN = "PEN"
    MODE_ERASER = "ERASER"
    MODE_RECT = "RECT"
    MODE_LINE = "LINE"
    MODE_MOSAIC = "MOSAIC"

    def __init__(self, floating: "FloatingImageWindow") -> None:
        super().__init__(floating)
        self.floating = floating
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#CBD5E1")

        self._closed_notified = False
        self._drag_offset: Optional[Tuple[int, int]] = None
        self.current_color = "#FF0000"

        container = tk.Frame(self, bg="#FFFFFF", padx=8, pady=8)
        container.pack(padx=1, pady=1)

        row1 = tk.Frame(container, bg="#FFFFFF")
        row1.pack(fill=tk.X, pady=(0, 5))

        self.btn_pen = tk.Button(
            row1, text="펜", width=4, font=make_font(9, bold=True),
            command=lambda: self._select_mode(self.MODE_PEN)
        )
        self.btn_eraser = tk.Button(
            row1, text="지우개", width=6, font=make_font(9),
            command=lambda: self._select_mode(self.MODE_ERASER)
        )
        self.btn_rect = tk.Button(
            row1, text="사각형", width=6, font=make_font(9),
            command=lambda: self._select_mode(self.MODE_RECT)
        )
        self.btn_line = tk.Button(
            row1, text="직선", width=5, font=make_font(9),
            command=lambda: self._select_mode(self.MODE_LINE)
        )
        self.btn_mosaic = tk.Button(
            row1, text="모자이크", width=7, font=make_font(9),
            command=lambda: self._select_mode(self.MODE_MOSAIC)
        )
        self.btn_undo = tk.Button(
            row1, text="←", width=3, font=make_font(9, bold=True),
            command=self.floating.undo, state=tk.DISABLED
        )
        self.btn_redo = tk.Button(
            row1, text="→", width=3, font=make_font(9, bold=True),
            command=self.floating.redo, state=tk.DISABLED
        )
        self.btn_accept = tk.Button(
            row1, text="적용", width=5, bg="#10B981", fg="#FFFFFF",
            font=make_font(9, bold=True), command=self.accept_changes
        )
        self.btn_cancel = tk.Button(
            row1, text="취소", width=5, bg="#F43F5E", fg="#FFFFFF",
            font=make_font(9, bold=True), command=self.cancel_changes
        )
        for w in (
            self.btn_pen, self.btn_eraser, self.btn_rect, self.btn_line, self.btn_mosaic,
            self.btn_undo, self.btn_redo, self.btn_accept, self.btn_cancel
        ):
            w.pack(side=tk.LEFT, padx=2)

        row2 = tk.Frame(container, bg="#FFFFFF")
        row2.pack(fill=tk.X, pady=(0, 5))

        tk.Label(row2, text="굵기", bg="#FFFFFF", font=make_font(9)).pack(side=tk.LEFT, padx=(2, 4))
        self.size_var = tk.IntVar(value=5)
        self.size_scale = tk.Scale(
            row2,
            from_=3,
            to=72,
            orient=tk.HORIZONTAL,
            variable=self.size_var,
            showvalue=False,
            length=190,
            bg="#FFFFFF",
            highlightthickness=0,
            command=self._on_size_changed,
        )
        self.size_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.size_label = tk.Label(row2, text="5px", width=5, bg="#FFFFFF", font=make_font(9))
        self.size_label.pack(side=tk.LEFT, padx=4)
        self.btn_color = tk.Button(
            row2, text="색상", width=6, bg=self.current_color, fg="#FFFFFF",
            font=make_font(9, bold=True), command=self._pick_color
        )
        self.btn_color.pack(side=tk.LEFT, padx=2)

        row3 = tk.Frame(container, bg="#FFFFFF")
        row3.pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            row3, text="Pillow:", bg="#FFFFFF", fg="#0284C7", font=make_font(9, bold=True)
        ).pack(side=tk.LEFT, padx=(2, 4))
        tk.Button(
            row3,
            text="원본",
            bg="#E0F2FE",
            fg="#0369A1",
            font=make_font(8, bold=True),
            padx=5,
            command=self.floating.restore_original_image,
        ).pack(side=tk.LEFT, padx=2)
        for eff in get_effect_list():
            short = eff.label.split("(")[0]
            tk.Button(
                row3,
                text=short,
                bg="#F1F5F9",
                fg="#0F172A",
                font=make_font(8),
                padx=5,
                command=lambda k=eff.key: self.floating.apply_inline_effect(k),
            ).pack(side=tk.LEFT, padx=2)

        self.help_var = tk.StringVar()
        self.help_label = tk.Label(
            container, textvariable=self.help_var, bg="#FFFFFF", fg="#475569", font=make_font(8)
        )
        self.help_label.pack(fill=tk.X)

        for w in (container, row2, row3, self.help_label):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._on_drag)
            w.bind("<ButtonRelease-1>", self._end_drag)

        self._refresh_mode_styles()
        self._update_help_label()

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag_offset is not None:
            self.geometry(
                fmt_pos(event.x_root - self._drag_offset[0], event.y_root - self._drag_offset[1])
            )

    def _end_drag(self, _event: tk.Event) -> None:
        self._drag_offset = None

    def _refresh_mode_styles(self) -> None:
        mapping = {
            self.MODE_PEN: self.btn_pen,
            self.MODE_ERASER: self.btn_eraser,
            self.MODE_RECT: self.btn_rect,
            self.MODE_LINE: self.btn_line,
            self.MODE_MOSAIC: self.btn_mosaic,
        }
        for mode, btn in mapping.items():
            if mode == self.floating.draw_mode:
                bg = "#BAE6FD" if mode == self.MODE_MOSAIC else "#E2E8F0"
                btn.configure(bg=bg, fg="#0F172A", font=make_font(9, bold=True))
            else:
                btn.configure(bg="#F8FAFC", fg="#334155", font=make_font(9, bold=False))

    def _select_mode(self, mode: str) -> None:
        self.floating.draw_mode = mode
        self._refresh_mode_styles()
        self._update_help_label()

    def _on_size_changed(self, value: str) -> None:
        val = int(float(value))
        self.size_label.configure(text=f"{val}px")
        self.floating.brush_size = val
        self._update_help_label()

    def _update_help_label(self) -> None:
        mode = self.floating.draw_mode
        if mode == self.MODE_PEN:
            self.help_var.set("좌클릭: 펜 그리기  |  우클릭: 투명 지우개")
        elif mode == self.MODE_ERASER:
            self.help_var.set("좌클릭 드래그: 투명 지우개 (원본 이미지는 유지됨)")
        elif mode == self.MODE_RECT:
            self.help_var.set("좌클릭: 채워진 사각형  |  우클릭: 빈 테두리 사각형")
        elif mode == self.MODE_MOSAIC:
            block = max(4, self.size_var.get() // 3 + 4)
            self.help_var.set(f"좌클릭 드래그: 영역 즉시 NumPy 모자이크 (블록 {block}px)")
        else:
            block = max(4, self.size_var.get() // 3 + 4)
            self.help_var.set(f"좌클릭: 직선 그리기  |  우클릭: NumPy 모자이크 (블록 {block}px)")

    def _pick_color(self) -> None:
        _, hex_col = colorchooser.askcolor(
            color=self.current_color, title="그리기 색상 선택", parent=self
        )
        if hex_col:
            self.current_color = hex_col
            self.floating.brush_color = hex_col
            r, g, b = int(hex_col[1:3], 16), int(hex_col[3:5], 16), int(hex_col[5:7], 16)
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            self.btn_color.configure(bg=hex_col, fg="#0F172A" if lum > 160 else "#FFFFFF")

    def update_history_buttons(self, can_undo: bool, can_redo: bool) -> None:
        self.btn_undo.configure(state=tk.NORMAL if can_undo else tk.DISABLED)
        self.btn_redo.configure(state=tk.NORMAL if can_redo else tk.DISABLED)

    def position_near(self, tx: int, ty: int, tw: int, th: int) -> None:
        self.update_idletasks()
        bw = self.winfo_reqwidth()
        bh = self.winfo_reqheight()
        mon = Win32Helper.get_monitor_at(tx + tw // 2, ty + th // 2)["work"]
        ax, ay, aw, ah = mon
        x = max(ax + 8, min(tx + tw // 2 - bw // 2, ax + aw - bw - 8))
        y = ty + th + 8
        if y + bh > ay + ah - 8:
            y = max(ay + 8, ty - bh - 8)
        self.geometry(fmt_geom(bw, bh, x, y))

    def accept_changes(self) -> None:
        if not self._closed_notified:
            self._closed_notified = True
            self.floating.finish_editing(apply=True)
            self.destroy()

    def cancel_changes(self) -> None:
        if not self._closed_notified:
            self._closed_notified = True
            self.floating.finish_editing(apply=False)
            self.destroy()


class FloatingImageWindow(tk.Toplevel):

    MAX_UNDO_STEPS = 15

    def __init__(
        self,
        master: tk.Misc,
        pil_img: Image.Image,
        x: int,
        y: int,
        app_controller: "ScreenshotApp",
        align_center: bool = False,
        capture_mode: str = "영역 캡처",
    ) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.app_controller = app_controller
        self.capture_mode = capture_mode
        self.applied_effect_label = "원본"

        self.original_pil = pil_img.convert("RGBA").copy()
        self.base_pil = self.original_pil.copy()
        self.draw_pil = Image.new("RGBA", self.base_pil.size, (0, 0, 0, 0))
        self.w, self.h = self.base_pil.size

        self.is_drawing_mode = False
        self.draw_mode = EditBarWindow.MODE_PEN
        self.brush_size = 5
        self.brush_color = "#FF0000"
        self.history: List[Tuple[Image.Image, Image.Image, str]] = []
        self.history_index = 0
        self._edit_start_snapshot: Optional[Tuple[Image.Image, str]] = None

        self._always_on_top = True
        self._is_holding = False
        self._active_button = 0
        self._drag_offset = (0, 0)
        self._start_pos = (0, 0)
        self._prev_pos = (0, 0)
        self._end_pos = (0, 0)
        self._preview_rect: Optional[Tuple[int, int, int, int]] = None

        self.quick_bar: Optional[QuickBarWindow] = None
        self.edit_bar: Optional[EditBarWindow] = None
        self.pin_bar: Optional[PinActionBar] = None
        self._tk_photo: Optional[ImageTk.PhotoImage] = None

        if align_center:
            cx, cy = Win32Helper.get_cursor_pos()
            ax, ay, aw, ah = Win32Helper.get_monitor_at(cx, cy)["work"]
            x = ax + (aw - self.w) // 2
            y = ay + (ah - self.h) // 2
        self.geometry(fmt_geom(self.w, self.h, x, y))

        self.canvas = tk.Canvas(
            self, width=self.w, height=self.h, highlightthickness=0, bd=0
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.bind("<ButtonPress-1>", lambda e: self._on_press(e, 1))
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_release(e, 1))
        self.canvas.bind("<ButtonPress-3>", lambda e: self._on_press(e, 3))
        self.canvas.bind("<B3-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_release(e, 3))
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)

        self.bind("<Escape>", self._on_escape)
        self.bind("<Control-z>", lambda _e: self._on_undo_shortcut())
        self.bind("<Control-Z>", lambda _e: self._on_undo_shortcut())
        self.bind("<Control-y>", lambda _e: self._on_redo_shortcut())
        self.bind("<Control-Y>", lambda _e: self._on_redo_shortcut())
        self.bind("<Control-s>", lambda _e: self._on_save_shortcut())
        self.bind("<Control-S>", lambda _e: self._on_save_shortcut())
        self.bind("<Control-c>", lambda _e: self._on_copy_shortcut())
        self.bind("<Control-C>", lambda _e: self._on_copy_shortcut())

        self._render_canvas()
        self.pin_bar = PinActionBar(self)
        self.pin_bar.position_near(x, y, self.w, self.h)
        self.focus_force()

    def merged_pil(self) -> Image.Image:
        return Image.alpha_composite(self.base_pil, self.draw_pil)

    def _render_canvas(self) -> None:
        comp = self.merged_pil().copy()
        draw = ImageDraw.Draw(comp)
        if self.is_drawing_mode and self._is_holding:
            if self.draw_mode == EditBarWindow.MODE_RECT and self._preview_rect:
                x1, y1, x2, y2 = self._preview_rect
                if self._active_button == 1:
                    draw.rectangle([x1, y1, x2, y2], fill=self.brush_color)
                elif self._active_button == 3:
                    draw.rectangle([x1, y1, x2, y2], outline=self.brush_color, width=self.brush_size)
            elif self.draw_mode == EditBarWindow.MODE_MOSAIC and self._preview_rect:
                x1, y1, x2, y2 = self._preview_rect
                draw.rectangle([x1, y1, x2, y2], outline="#0EA5E9", width=2)
            elif self.draw_mode == EditBarWindow.MODE_LINE:
                if self._active_button == 1:
                    draw.line(
                        [self._start_pos, self._end_pos],
                        fill=self.brush_color,
                        width=self.brush_size,
                    )
                elif self._active_button == 3 and self._preview_rect:
                    x1, y1, x2, y2 = self._preview_rect
                    draw.rectangle([x1, y1, x2, y2], outline="#38BDF8", width=2)

        border_col = "#38BDF8" if self.is_drawing_mode else "#94A3B8"
        draw.rectangle([0, 0, self.w - 1, self.h - 1], outline=border_col, width=1)

        self._tk_photo = ImageTk.PhotoImage(comp, master=self)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self._tk_photo)

    def apply_inline_effect(self, effect_key: str) -> None:
        self.base_pil = apply_named_effect(self.base_pil, effect_key).convert("RGBA")
        self.applied_effect_label = effect_key
        if self.is_drawing_mode:
            self._push_history()
        else:
            merged = self.merged_pil()
            self.app_controller.last_captured_pil = merged.copy()
            self.app_controller.add_to_session_gallery(merged, mode=f"필터({effect_key})")
            ImageSaver.copy_to_clipboard(merged)
            self.app_controller.notify("필터 적용", f"{effect_key} 필터를 적용했습니다.")
        self._render_canvas()

    def restore_original_image(self) -> None:
        self.base_pil = self.original_pil.copy()
        self.applied_effect_label = "원본"
        if self.is_drawing_mode:
            self._push_history()
        else:
            self.draw_pil = Image.new("RGBA", self.base_pil.size, (0, 0, 0, 0))
            merged = self.merged_pil()
            self.app_controller.last_captured_pil = merged.copy()
            ImageSaver.copy_to_clipboard(merged)
            self.app_controller.notify("원본 복원", "필터를 해제하고 원본 이미지로 복원했습니다.")
        self._render_canvas()

    def start_editing(self, initial_mode: str = EditBarWindow.MODE_PEN) -> None:
        if self.edit_bar is not None and self.edit_bar.winfo_exists():
            self.edit_bar._select_mode(initial_mode)
            self.edit_bar.lift()
            return
        if self.pin_bar is not None and self.pin_bar.winfo_exists():
            self.pin_bar.withdraw()
        self.is_drawing_mode = True
        self.draw_mode = initial_mode
        self._is_holding = False
        self._active_button = 0
        self._edit_start_snapshot = (self.base_pil.copy(), self.applied_effect_label)
        self.history = [(self.base_pil.copy(), self.draw_pil.copy(), self.applied_effect_label)]
        self.history_index = 0

        self.edit_bar = EditBarWindow(self)
        self.brush_size = self.edit_bar.size_var.get()
        self.brush_color = self.edit_bar.current_color
        self.edit_bar.position_near(self.winfo_x(), self.winfo_y(), self.w, self.h)
        self.canvas.configure(cursor="crosshair")
        self._render_canvas()

    def finish_editing(self, apply: bool) -> None:
        if apply:
            self.base_pil = self.merged_pil()
            self.app_controller.last_captured_pil = self.base_pil.copy()
            self.app_controller.add_to_session_gallery(self.base_pil, mode="편집 완료")
            ImageSaver.copy_to_clipboard(self.base_pil)
        elif self._edit_start_snapshot is not None:
            snap_pil, snap_lbl = self._edit_start_snapshot
            self.base_pil = snap_pil.copy()
            self.applied_effect_label = snap_lbl
        self._edit_start_snapshot = None
        self.draw_pil = Image.new("RGBA", self.base_pil.size, (0, 0, 0, 0))
        self.history.clear()
        self.history_index = 0
        self.is_drawing_mode = False
        self._is_holding = False
        self._active_button = 0
        self._preview_rect = None
        self.edit_bar = None
        self.canvas.configure(cursor="arrow")
        self._render_canvas()
        if self.pin_bar is not None and self.pin_bar.winfo_exists():
            self.pin_bar.position_near(self.winfo_x(), self.winfo_y(), self.w, self.h)
            self.pin_bar.deiconify()
            self.pin_bar.lift()

    def _push_history(self) -> None:
        self.history = self.history[: self.history_index + 1]
        self.history.append((self.base_pil.copy(), self.draw_pil.copy(), self.applied_effect_label))
        max_len = self.MAX_UNDO_STEPS + 1
        if len(self.history) > max_len:
            self.history = self.history[-max_len:]
        self.history_index = len(self.history) - 1
        self._sync_history_buttons()

    def _sync_history_buttons(self) -> None:
        if self.edit_bar is not None and self.edit_bar.winfo_exists():
            self.edit_bar.update_history_buttons(
                self.history_index > 0,
                self.history_index < len(self.history) - 1,
            )

    def undo(self) -> None:
        if not self.is_drawing_mode or self.history_index <= 0:
            return
        self.history_index -= 1
        base, draw, eff_lbl = self.history[self.history_index]
        self.base_pil = base.copy()
        self.draw_pil = draw.copy()
        self.applied_effect_label = eff_lbl
        self._sync_history_buttons()
        self._render_canvas()

    def redo(self) -> None:
        if not self.is_drawing_mode or self.history_index >= len(self.history) - 1:
            return
        self.history_index += 1
        base, draw, eff_lbl = self.history[self.history_index]
        self.base_pil = base.copy()
        self.draw_pil = draw.copy()
        self.applied_effect_label = eff_lbl
        self._sync_history_buttons()
        self._render_canvas()

    def _on_undo_shortcut(self) -> None:
        if self.is_drawing_mode:
            self.undo()

    def _on_redo_shortcut(self) -> None:
        if self.is_drawing_mode:
            self.redo()

    def _on_save_shortcut(self) -> None:
        if not self.is_drawing_mode:
            self._quick_save_and_close()

    def _on_copy_shortcut(self) -> None:
        if not self.is_drawing_mode:
            ImageSaver.copy_to_clipboard(self.merged_pil())
            self.app_controller.notify("클립보드 복사", "플로팅 이미지를 복사했습니다.")

    def _quick_save_and_close(self) -> None:
        try:
            merged = self.merged_pil()
            path = ImageSaver.save(merged, self.app_controller.settings)
            self.app_controller.record_to_db(
                mode=self.capture_mode,
                action="플로팅 저장",
                pil_img=merged,
                effect=self.applied_effect_label,
                saved_path=path,
            )
            self.app_controller.notify("이미지 저장됨", os.path.basename(path))
            self.close_window()
        except Exception as exc:
            messagebox.showwarning("저장 오류", str(exc), parent=self)

    def _paint_pen_segment(self, p1: Tuple[int, int], p2: Tuple[int, int], erase: bool) -> None:
        if erase:
            alpha = self.draw_pil.getchannel("A")
            adraw = ImageDraw.Draw(alpha)
            adraw.line([p1, p2], fill=0, width=self.brush_size)
            r = max(1, self.brush_size // 2)
            for px, py in (p1, p2):
                adraw.ellipse([px - r, py - r, px + r, py + r], fill=0)
            self.draw_pil.putalpha(alpha)
        else:
            draw = ImageDraw.Draw(self.draw_pil)
            draw.line([p1, p2], fill=self.brush_color, width=self.brush_size)
            r = max(1, self.brush_size // 2)
            for px, py in (p1, p2):
                draw.ellipse([px - r, py - r, px + r, py + r], fill=self.brush_color)

    def _on_double_click(self, _event: tk.Event) -> None:
        if not self.is_drawing_mode:
            self.start_editing()

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if self.is_drawing_mode:
            return
        try:
            cur = float(self.attributes("-alpha"))
        except Exception:
            cur = 1.0
        delta = 0.08 if event.delta > 0 else -0.08
        nxt = max(0.25, min(1.0, cur + delta))
        self.attributes("-alpha", nxt)

    def _on_press(self, event: tk.Event, button: int) -> None:
        self.focus_force()
        if not self.is_drawing_mode:
            if button == 1:
                self._is_holding = True
                self._active_button = 1
                self._drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())
                if self.pin_bar is not None and self.pin_bar.winfo_exists():
                    self.pin_bar.withdraw()
                if self.quick_bar is None or not self.quick_bar.winfo_exists():
                    self.quick_bar = QuickBarWindow(self)
                self.quick_bar.show_at_top_center(event.x_root, event.y_root)
            return

        self._is_holding = True
        self._active_button = button
        self._start_pos = (event.x, event.y)
        self._prev_pos = (event.x, event.y)
        self._end_pos = (event.x, event.y)
        self._preview_rect = None
        if self.draw_mode in (EditBarWindow.MODE_PEN, EditBarWindow.MODE_ERASER):
            erase = (self.draw_mode == EditBarWindow.MODE_ERASER) or (button == 3)
            self._paint_pen_segment(self._start_pos, self._start_pos, erase=erase)
            self._render_canvas()

    def _on_motion(self, event: tk.Event) -> None:
        if not self._is_holding:
            return
        if not self.is_drawing_mode:
            if self._active_button == 1:
                self.geometry(
                    fmt_pos(event.x_root - self._drag_offset[0], event.y_root - self._drag_offset[1])
                )
                if self.quick_bar is not None and self.quick_bar.winfo_exists():
                    self.quick_bar.lift()
                    self.quick_bar.set_hover(self.quick_bar.hit_test(event.x_root, event.y_root))
            return

        if self.draw_mode in (EditBarWindow.MODE_PEN, EditBarWindow.MODE_ERASER):
            erase = (self.draw_mode == EditBarWindow.MODE_ERASER) or (self._active_button == 3)
            self._paint_pen_segment(self._prev_pos, (event.x, event.y), erase=erase)
            self._prev_pos = (event.x, event.y)
        elif self.draw_mode in (EditBarWindow.MODE_RECT, EditBarWindow.MODE_MOSAIC):
            self._preview_rect = (
                min(self._start_pos[0], event.x),
                min(self._start_pos[1], event.y),
                max(self._start_pos[0], event.x),
                max(self._start_pos[1], event.y),
            )
        elif self.draw_mode == EditBarWindow.MODE_LINE:
            if self._active_button == 1:
                self._end_pos = (event.x, event.y)
            else:
                self._preview_rect = (
                    min(self._start_pos[0], event.x),
                    min(self._start_pos[1], event.y),
                    max(self._start_pos[0], event.x),
                    max(self._start_pos[1], event.y),
                )
        self._render_canvas()

    def _on_release(self, event: tk.Event, button: int) -> None:
        if not self.is_drawing_mode:
            if button == 3:
                self._show_context_menu(event.x_root, event.y_root)
                return
            if not self._is_holding:
                return
            self._is_holding = False
            zone = QuickBarWindow.ZONE_NONE
            if self.quick_bar is not None and self.quick_bar.winfo_exists():
                zone = self.quick_bar.hit_test(event.x_root, event.y_root)
                self.quick_bar.destroy()
                self.quick_bar = None
            if zone == QuickBarWindow.ZONE_CLOSE:
                self.close_window()
            elif zone == QuickBarWindow.ZONE_SAVE:
                self._quick_save_and_close()
            elif zone == QuickBarWindow.ZONE_SAVE_AS:
                self._save_as_action()
            elif self.winfo_exists() and self.pin_bar is not None and self.pin_bar.winfo_exists():
                self.pin_bar.position_near(self.winfo_x(), self.winfo_y(), self.w, self.h)
                self.pin_bar.deiconify()
                self.pin_bar.lift()
            return

        if not self._is_holding:
            return
        self._is_holding = False
        btn = self._active_button
        self._active_button = 0

        if self.draw_mode == EditBarWindow.MODE_RECT and self._preview_rect:
            x1, y1, x2, y2 = self._preview_rect
            draw = ImageDraw.Draw(self.draw_pil)
            if btn == 1:
                draw.rectangle([x1, y1, x2, y2], fill=self.brush_color)
            elif btn == 3:
                draw.rectangle([x1, y1, x2, y2], outline=self.brush_color, width=self.brush_size)
        elif self.draw_mode == EditBarWindow.MODE_MOSAIC and self._preview_rect:
            block_size = max(4, self.brush_size // 3 + 4)
            self.base_pil = numpy_block_mosaic(
                self.base_pil, self._preview_rect, block_size=block_size
            ).convert("RGBA")
            self.applied_effect_label = "numpy_mosaic"
        elif self.draw_mode == EditBarWindow.MODE_LINE:
            if btn == 1:
                draw = ImageDraw.Draw(self.draw_pil)
                draw.line([self._start_pos, self._end_pos], fill=self.brush_color, width=self.brush_size)
            elif btn == 3 and self._preview_rect:
                block_size = max(4, self.brush_size // 3 + 4)
                self.base_pil = numpy_block_mosaic(
                    self.base_pil, self._preview_rect, block_size=block_size
                ).convert("RGBA")
                self.applied_effect_label = "numpy_mosaic"

        self._preview_rect = None
        self._push_history()
        self._render_canvas()

    def _save_as_action(self) -> None:
        try:
            merged = self.merged_pil()
            saved = ImageSaver.save_as(self, merged, self.app_controller.settings)
            if saved:
                self.app_controller.record_to_db(
                    mode=self.capture_mode,
                    action="다른 이름 저장",
                    pil_img=merged,
                    effect=self.applied_effect_label,
                    saved_path=saved,
                )
                self.app_controller.notify("이미지 저장됨", os.path.basename(saved))
                self.close_window()
        except Exception as exc:
            messagebox.showwarning("저장 오류", str(exc), parent=self)

    def _show_context_menu(self, gx: int, gy: int) -> None:
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="편집 및 그리기", command=self.start_editing)
        if is_ocr_available():
            menu.add_command(
                label="글자 추출 (OCR)",
                command=lambda: self.app_controller.handle_ocr_pil(self.merged_pil(), open_dialog=True),
            )

        filter_menu = tk.Menu(menu, tearoff=0)
        filter_menu.add_command(label="원본으로 복원", command=self.restore_original_image)
        filter_menu.add_separator()
        for eff in get_effect_list():
            filter_menu.add_command(
                label=eff.label,
                command=lambda k=eff.key: self.apply_inline_effect(k),
            )
        menu.add_cascade(label="영상처리 필터 (Pillow·NumPy)", menu=filter_menu)

        menu.add_command(
            label="RGB 히스토그램·캡처 통계 (Matplotlib·SQLite)",
            command=lambda: self.app_controller.show_analytics_dialog(self.merged_pil()),
        )
        menu.add_command(
            label="임시 캡처 갤러리 열기",
            command=self.app_controller.show_session_gallery,
        )
        menu.add_command(
            label="미니 스튜디오로 열기",
            command=lambda: self.app_controller.open_in_tk_studio(self.merged_pil()),
        )
        menu.add_separator()
        menu.add_command(label="클립보드 복사 (Ctrl+C)", command=self._on_copy_shortcut)
        menu.add_command(label="즉시 저장 (Ctrl+S)", command=self._quick_save_and_close)
        menu.add_command(label="다른 이름으로 저장", command=self._save_as_action)
        menu.add_separator()
        menu.add_command(
            label="항상 위 해제" if self._always_on_top else "항상 위 설정",
            command=self._toggle_always_on_top,
        )

        op_menu = tk.Menu(menu, tearoff=0)
        op_menu.add_command(label="100%", command=lambda: self.attributes("-alpha", 1.0))
        op_menu.add_command(label="50%", command=lambda: self.attributes("-alpha", 0.5))
        op_menu.add_command(label="30%", command=lambda: self.attributes("-alpha", 0.3))
        menu.add_cascade(label="투명도 설정", menu=op_menu)

        menu.add_separator()
        menu.add_command(label="플로팅 삭제 (ESC)", command=self.close_window)
        menu.add_command(label="모든 플로팅 삭제", command=self.app_controller.close_all_floating)

        try:
            menu.tk_popup(gx, gy)
        finally:
            menu.grab_release()

    def _toggle_always_on_top(self) -> None:
        self._always_on_top = not self._always_on_top
        self.attributes("-topmost", self._always_on_top)

    def _on_escape(self, _event: tk.Event) -> None:
        if self.is_drawing_mode and self.edit_bar is not None and self.edit_bar.winfo_exists():
            self.edit_bar.cancel_changes()
        else:
            self.close_window()

    def close_window(self) -> None:
        if self.pin_bar is not None and self.pin_bar.winfo_exists():
            self.pin_bar.destroy()
            self.pin_bar = None
        if self.quick_bar is not None and self.quick_bar.winfo_exists():
            self.quick_bar.destroy()
            self.quick_bar = None
        if self.edit_bar is not None and self.edit_bar.winfo_exists():
            self.edit_bar.destroy()
            self.edit_bar = None
        self.app_controller.unregister_floating(self)
        if self.winfo_exists():
            self.destroy()


class CaptureOverlay(tk.Toplevel):

    def __init__(
        self,
        master: tk.Misc,
        app_controller: "ScreenshotApp",
        screen_pil: Image.Image,
        vrect: Tuple[int, int, int, int],
        ocr_mode: bool = False,
    ) -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.screen_pil = screen_pil.convert("RGBA")
        self.dim_pil = ImageEnhance.Brightness(self.screen_pil).enhance(0.48)
        self.vx, self.vy, self.vw, self.vh = vrect
        self.ocr_enabled = is_ocr_available()
        self.ocr_mode = bool(ocr_mode and self.ocr_enabled)

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(fmt_geom(self.vw, self.vh, self.vx, self.vy))

        self.is_holding = False
        self.show_guide = True
        self.ctrl_held = False
        self.warning_text = ""
        self._original_mouse_speed = Win32Helper.get_mouse_speed()
        self._active_btn = 1
        self._start_pos = (0, 0)
        self._cursor_pos = (0, 0)
        self._sel_rect: Optional[Tuple[int, int, int, int]] = None

        self._dim_photo = ImageTk.PhotoImage(self.dim_pil, master=self)
        self._sel_photo: Optional[ImageTk.PhotoImage] = None
        self._loupe_photo: Optional[ImageTk.PhotoImage] = None

        mon_work = Win32Helper.get_monitor_at(self.vx + 100, self.vy + 100)["work"]
        ax, ay, _, ah = mon_work
        lx = ax - self.vx + 20
        guide_h = 198 if self.ocr_enabled else 178
        ly = ay - self.vy + ah // 2 - (guide_h // 2)
        self.guide_rect = (lx, ly, lx + 310, ly + guide_h)

        self.canvas = tk.Canvas(
            self, width=self.vw, height=self.vh, highlightthickness=0, bd=0, cursor="crosshair"
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.bind("<ButtonPress-1>", lambda e: self._on_press(e, 1))
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_release(e, 1))
        self.canvas.bind("<ButtonPress-3>", lambda e: self._on_press(e, 3))
        self.canvas.bind("<B3-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_release(e, 3))
        self.canvas.bind("<Motion>", self._on_hover_motion)

        self.bind("<KeyPress-Control_L>", self._on_ctrl_press)
        self.bind("<KeyPress-Control_R>", self._on_ctrl_press)
        self.bind("<KeyRelease-Control_L>", self._on_ctrl_release)
        self.bind("<KeyRelease-Control_R>", self._on_ctrl_release)
        self.bind("<Escape>", lambda _e: self.close_overlay())
        self.bind("w", lambda _e: self._switch_mode("window"))
        self.bind("W", lambda _e: self._switch_mode("window"))
        self.bind("s", lambda _e: self._switch_mode("monitor"))
        self.bind("S", lambda _e: self._switch_mode("monitor"))
        if self.ocr_enabled:
            self.bind("t", lambda _e: self._toggle_ocr_mode())
            self.bind("T", lambda _e: self._toggle_ocr_mode())

        self._redraw()
        self.lift()
        self.focus_force()

    def _toggle_ocr_mode(self) -> None:
        if not self.ocr_enabled:
            return
        self.ocr_mode = not self.ocr_mode
        self.warning_text = ""
        self.show_guide = True
        self._redraw()

    def _restore_mouse_speed(self) -> None:
        if self.ctrl_held:
            Win32Helper.set_mouse_speed(self._original_mouse_speed)
            self.ctrl_held = False

    def _switch_mode(self, mode: str) -> None:
        self.close_overlay()
        if mode == "window":
            self.app_controller.start_window_capture()
        elif mode == "monitor":
            self.app_controller.start_monitor_capture()

    def _redraw(self) -> None:
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self._dim_photo)
        accent = "#10B981" if self.ocr_mode else "#38BDF8"

        if self.is_holding and self._sel_rect:
            x1, y1, x2, y2 = self._sel_rect
            if x2 - x1 > 1 and y2 - y1 > 1:
                crop = self.screen_pil.crop((x1, y1, x2, y2))
                self._sel_photo = ImageTk.PhotoImage(crop, master=self)
                self.canvas.create_image(x1, y1, anchor=tk.NW, image=self._sel_photo)
                self.canvas.create_rectangle(x1, y1, x2, y2, outline=accent, width=2)

                dim_txt = f"OCR  {x2 - x1} x {y2 - y1}" if self.ocr_mode else f"{x2 - x1} x {y2 - y1}"
                by = y1 - 24 if y1 >= 28 else y1 + 4
                bw = max(84, len(dim_txt) * 9 + 16)
                self.canvas.create_rectangle(
                    x1, by, x1 + bw, by + 22, fill="#0F172A", outline=accent
                )
                self.canvas.create_text(
                    x1 + bw // 2, by + 11, text=dim_txt, fill="#F8FAFC", font=make_font(9, bold=True)
                )

        if self.show_guide:
            gx1, gy1, gx2, gy2 = self.guide_rect
            self.canvas.create_rectangle(gx1, gy1, gx2, gy2, fill="#0F172A", outline=accent, width=2)
            guide_title = "Bubblin' Capture — OCR 모드" if self.ocr_mode else "Bubblin' Capture"
            self.canvas.create_text(
                gx1 + 14, gy1 + 14, anchor=tk.NW,
                text=guide_title, fill=accent, font=make_font(11, bold=True)
            )
            if self.ocr_mode:
                guide_text = (
                    "좌클릭 드래그 : 글자 추출 창 + 복사\n"
                    "우클릭 드래그 : 클립보드에 즉시 복사\n"
                    "T : 일반 이미지 캡처 전환\n"
                    "W / S : 창 / 모니터 캡처\n"
                    "Ctrl 홀드 : 감속 + 4배율 돋보기\n"
                    "ESC : 취소"
                )
            else:
                ocr_line = "T : 글자 추출(OCR) 모드 전환\n" if self.ocr_enabled else ""
                guide_text = (
                    "좌클릭 드래그 : 플로팅 이미지로 캡처\n"
                    "우클릭 드래그 : 즉시 저장 / 복사\n"
                    f"{ocr_line}"
                    "W / S : 창 선택 / 모니터 캡처\n"
                    "Ctrl 홀드 : 감속 + 4배율 돋보기\n"
                    "ESC : 취소"
                )
            self.canvas.create_text(
                gx1 + 14, gy1 + 44, anchor=tk.NW,
                text=guide_text, fill="#E2E8F0", font=make_font(9)
            )

        if self.warning_text:
            cx = self.vw // 2
            self.canvas.create_rectangle(cx - 210, 24, cx + 210, 58, fill="#DC2626", outline="")
            self.canvas.create_text(
                cx, 41, text=self.warning_text, fill="#FFFFFF", font=make_font(10, bold=True)
            )

        if self.ctrl_held:
            self._draw_magnifier(*self._cursor_pos)

    def _draw_magnifier(self, px: int, py: int) -> None:
        src_size = 30
        zoom_size = 120
        half = src_size // 2
        sx1 = max(0, px - half)
        sy1 = max(0, py - half)
        sx2 = min(self.vw, sx1 + src_size)
        sy2 = min(self.vh, sy1 + src_size)
        if sx2 - sx1 <= 0 or sy2 - sy1 <= 0:
            return

        lx = px + 20
        ly = py + 20
        if lx + zoom_size > self.vw:
            lx = px - zoom_size - 20
        if ly + zoom_size + 24 > self.vh:
            ly = py - zoom_size - 44

        patch = self.screen_pil.crop((sx1, sy1, sx2, sy2)).resize(
            (zoom_size, zoom_size), Image.Resampling.NEAREST
        )
        self._loupe_photo = ImageTk.PhotoImage(patch, master=self)
        self.canvas.create_image(lx, ly, anchor=tk.NW, image=self._loupe_photo)
        self.canvas.create_rectangle(lx, ly, lx + zoom_size, ly + zoom_size, outline="#38BDF8", width=2)
        self.canvas.create_line(lx, ly + zoom_size // 2, lx + zoom_size, ly + zoom_size // 2, fill="#EF4444")
        self.canvas.create_line(lx + zoom_size // 2, ly, lx + zoom_size // 2, ly + zoom_size, fill="#EF4444")

        self.canvas.create_rectangle(
            lx, ly + zoom_size, lx + zoom_size, ly + zoom_size + 22, fill="#0F172A", outline="#38BDF8"
        )
        self.canvas.create_text(
            lx + zoom_size // 2,
            ly + zoom_size + 11,
            text=f"({self.vx + px}, {self.vy + py})",
            fill="#F8FAFC",
            font=make_font(8, bold=True),
        )

    def _on_press(self, event: tk.Event, button: int) -> None:
        self.warning_text = ""
        self.show_guide = False
        self.is_holding = True
        self._active_btn = button
        self._start_pos = (event.x, event.y)
        self._cursor_pos = (event.x, event.y)
        self._sel_rect = (event.x, event.y, event.x, event.y)
        self._redraw()

    def _on_hover_motion(self, event: tk.Event) -> None:
        self._cursor_pos = (event.x, event.y)
        gx1, gy1, gx2, gy2 = self.guide_rect
        if self.show_guide and gx1 <= event.x <= gx2 and gy1 <= event.y <= gy2:
            self.show_guide = False
            self._redraw()
        elif self.ctrl_held:
            self._redraw()

    def _on_motion(self, event: tk.Event) -> None:
        if not self.is_holding:
            return
        self._cursor_pos = (event.x, event.y)
        self._sel_rect = (
            max(0, min(self._start_pos[0], event.x)),
            max(0, min(self._start_pos[1], event.y)),
            min(self.vw, max(self._start_pos[0], event.x)),
            min(self.vh, max(self._start_pos[1], event.y)),
        )
        self._redraw()

    def _on_release(self, event: tk.Event, button: int) -> None:
        if not self.is_holding or button != self._active_btn:
            return
        self.is_holding = False
        if not self._sel_rect:
            self._redraw()
            return
        x1, y1, x2, y2 = self._sel_rect
        w, h = x2 - x1, y2 - y1
        if w <= 1 or h <= 1:
            self._sel_rect = None
            self._redraw()
            return
        if self.ocr_mode:
            if w <= 4 or h <= 4:
                self._sel_rect = None
                self._redraw()
                return
            cropped = self.screen_pil.crop((x1, y1, x2, y2))
            self.close_overlay()
            self.app_controller.handle_ocr_pil(cropped, open_dialog=(button == 1))
            return
        if (w <= 15 or h <= 15) and button == 1:
            self.warning_text = "15x15 이하의 캡처는 우클릭 캡처만 지원합니다."
            self._sel_rect = None
            self._redraw()
            return

        cropped = self.screen_pil.crop((x1, y1, x2, y2))
        gx, gy = self.vx + x1, self.vy + y1
        self.close_overlay()
        self.app_controller.handle_captured_pil(
            cropped, gx, gy, is_right_click=(button == 3), capture_mode="영역 캡처"
        )

    def _on_ctrl_press(self, _event: tk.Event) -> None:
        if not self.ctrl_held:
            self._original_mouse_speed = Win32Helper.get_mouse_speed()
            Win32Helper.set_mouse_speed(1)
            self.ctrl_held = True
            cx, cy = Win32Helper.get_cursor_pos()
            self._cursor_pos = (cx - self.vx, cy - self.vy)
            self._redraw()

    def _on_ctrl_release(self, _event: tk.Event) -> None:
        if self.ctrl_held:
            self._restore_mouse_speed()
            self._redraw()

    def close_overlay(self) -> None:
        self._restore_mouse_speed()
        if self.app_controller.active_overlay is self:
            self.app_controller.active_overlay = None
        if self.winfo_exists():
            self.destroy()


class WindowSelectOverlay(tk.Toplevel):

    def __init__(self, master: tk.Misc, app_controller: "ScreenshotApp") -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.current_rect: Optional[Tuple[int, int, int, int]] = None
        self._after_id: Optional[str] = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.35)
        self.configure(bg="#0284C7", highlightbackground="#38BDF8", highlightthickness=2)
        self.geometry("1x1+-50+-50")

        self.bind("<ButtonPress-1>", lambda _e: self._capture(False))
        self.bind("<ButtonPress-3>", lambda _e: self._capture(True))
        self.bind("<Escape>", lambda _e: self.close_overlay())

        self.lift()
        self.focus_force()
        self._poll_window()

    def _poll_window(self) -> None:
        if not self.winfo_exists():
            return
        excludes = Win32Helper.expand_exclude_hwnds(self)
        rect = Win32Helper.get_window_rect_at_cursor(exclude_hwnds=excludes)
        if rect is None:
            self.current_rect = None
            self.attributes("-alpha", 0.01)
        else:
            self.attributes("-alpha", 0.35)
            if rect != self.current_rect:
                self.current_rect = rect
                x, y, w, h = rect
                self.geometry(fmt_geom(w, h, x, y))
        self._after_id = self.after(35, self._poll_window)

    def _capture(self, is_right: bool) -> None:
        target = self.current_rect
        self.close_overlay()
        self.master.update()
        time.sleep(0.04)
        if target:
            x, y, w, h = target
            img = Win32Helper.grab_rect(x, y, w, h)
            if img is not None:
                self.app_controller.handle_captured_pil(
                    img, x, y, is_right_click=is_right, capture_mode="창 캡처"
                )

    def close_overlay(self) -> None:
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        if self.app_controller.active_overlay is self:
            self.app_controller.active_overlay = None
        if self.winfo_exists():
            self.destroy()


class MonitorSelectOverlay(tk.Toplevel):

    def __init__(self, master: tk.Misc, app_controller: "ScreenshotApp") -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.current_rect = (0, 0, 1920, 1080)
        self._after_id: Optional[str] = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.35)
        self.configure(bg="#0F4B81")

        self.info_var = tk.StringVar()
        lbl = tk.Label(
            self,
            textvariable=self.info_var,
            bg="#0F172A",
            fg="#FFFFFF",
            font=make_font(15, bold=True),
            padx=24,
            pady=16,
        )
        lbl.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        for w in (self, lbl):
            w.bind("<ButtonPress-1>", lambda _e: self._capture(False))
            w.bind("<ButtonPress-3>", lambda _e: self._capture(True))
        self.bind("<Escape>", lambda _e: self.close_overlay())

        self.lift()
        self.focus_force()
        self._poll_monitor()

    def _poll_monitor(self) -> None:
        if not self.winfo_exists():
            return
        px, py = Win32Helper.get_cursor_pos()
        rect = Win32Helper.get_monitor_at(px, py)["monitor"]
        if rect != self.current_rect:
            self.current_rect = rect
            x, y, w, h = rect
            self.geometry(fmt_geom(w, h, x, y))
            self.info_var.set(
                f"모니터 캡처 ({w} x {h})\n"
                "좌클릭: 플로팅 이미지  |  우클릭: 즉시 저장/복사  |  ESC: 취소"
            )
        self._after_id = self.after(35, self._poll_monitor)

    def _capture(self, is_right: bool) -> None:
        x, y, w, h = self.current_rect
        self.close_overlay()
        self.master.update()
        time.sleep(0.04)
        img = Win32Helper.grab_rect(x, y, w, h)
        if img is not None:
            self.app_controller.handle_captured_pil(
                img, x, y, is_right_click=is_right, capture_mode="모니터 캡처"
            )

    def close_overlay(self) -> None:
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        if self.app_controller.active_overlay is self:
            self.app_controller.active_overlay = None
        if self.winfo_exists():
            self.destroy()


_MODIFIER_VKS = {16, 17, 18, 20, 21, 25, 91, 92, 160, 161, 162, 163, 164, 165}
_VK_KEY_MAP: Dict[int, str] = {
    32: "space",
    9: "tab",
    13: "enter",
    8: "backspace",
    44: "print_screen",
    45: "insert",
    46: "delete",
    36: "home",
    35: "end",
    33: "page_up",
    34: "page_down",
    37: "left",
    38: "up",
    39: "right",
    40: "down",
    189: "-",
    187: "=",
    219: "[",
    221: "]",
    220: "\\",
    186: ";",
    222: "'",
    188: ",",
    190: ".",
    191: "/",
    192: "`",
}
_KEYSYM_FALLBACK: Dict[str, str] = {
    "space": "space",
    "tab": "tab",
    "return": "enter",
    "backspace": "backspace",
    "print": "print_screen",
    "insert": "insert",
    "delete": "delete",
    "home": "home",
    "end": "end",
    "prior": "page_up",
    "next": "page_down",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "minus": "-",
    "equal": "=",
    "bracketleft": "[",
    "bracketright": "]",
    "backslash": "\\",
    "semicolon": ";",
    "apostrophe": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "grave": "`",
}


def vk_to_key_name(keycode: int, keysym: str = "") -> Optional[str]:
    if keycode in _MODIFIER_VKS:
        return None
    if 65 <= keycode <= 90:
        return chr(keycode).lower()
    if 48 <= keycode <= 57:
        return chr(keycode)
    if 96 <= keycode <= 105:
        return str(keycode - 96)
    if 112 <= keycode <= 123:
        return f"f{keycode - 111}"
    if keycode in _VK_KEY_MAP:
        return _VK_KEY_MAP[keycode]

    ks = (keysym or "").strip().lower()
    if ks in (
        "control_l", "control_r", "alt_l", "alt_r", "shift_l", "shift_r",
        "win_l", "win_r", "super_l", "super_r", "hangul", "hangul_hanja",
        "caps_lock", "??", ""
    ):
        return None
    if len(ks) == 1 and ks.isalnum():
        return ks
    if ks.startswith("f") and ks[1:].isdigit():
        return ks
    return _KEYSYM_FALLBACK.get(ks)


class HotkeyRecorderField(tk.Frame):

    def __init__(
        self,
        master: tk.Misc,
        default_hotkey: str,
        on_start_record=None,
    ) -> None:
        super().__init__(master, bg="#FFFFFF")
        self._value = default_hotkey
        self._default_hotkey = default_hotkey
        self._on_start_record = on_start_record
        self._recording = False

        self.box = tk.Label(
            self,
            text=format_hotkey_display(self._value),
            width=21,
            bg="#F8FAFC",
            fg="#0F172A",
            font=make_font(9, bold=True),
            relief=tk.SOLID,
            bd=1,
            padx=8,
            pady=4,
            cursor="hand2",
            takefocus=1,
        )
        self.box.pack(side=tk.LEFT)
        self.box.bind("<Button-1>", lambda _e: self.start_recording())

        self.btn_record = tk.Button(
            self,
            text="키 입력",
            command=self.start_recording,
            bg="#E0F2FE",
            fg="#0369A1",
            font=make_font(8, bold=True),
            bd=1,
            padx=7,
            pady=2,
            cursor="hand2",
        )
        self.btn_record.pack(side=tk.LEFT, padx=(5, 2))

        self.btn_reset = tk.Button(
            self,
            text="기본값",
            command=self.reset_default,
            bg="#F1F5F9",
            fg="#475569",
            font=make_font(8),
            bd=1,
            padx=6,
            pady=2,
            cursor="hand2",
        )
        self.btn_reset.pack(side=tk.LEFT, padx=(2, 0))

        self.box.bind("<KeyPress>", self._on_key_press)
        self.box.bind("<KeyRelease>", self._on_key_release)
        self.box.bind("<FocusOut>", lambda _e: self.stop_recording())

    def get_value(self) -> str:
        return self._value

    def set_value(self, expr: str) -> None:
        self._value = (expr or self._default_hotkey).strip().lower()
        self.stop_recording()

    def reset_default(self) -> None:
        self.set_value(self._default_hotkey)

    def start_recording(self) -> None:
        if self._on_start_record is not None:
            self._on_start_record(self)
        self._recording = True
        self.box.configure(
            text="키 조합 입력... (ESC 취소)",
            bg="#E0F2FE",
            fg="#0369A1",
            bd=2,
        )
        self.box.focus_set()

    def stop_recording(self) -> None:
        self._recording = False
        self.box.configure(
            text=format_hotkey_display(self._value),
            bg="#F8FAFC",
            fg="#0F172A",
            bd=1,
        )

    def process_key_event(
        self, keycode: int, keysym: str = "", mods: Optional[List[str]] = None
    ) -> str:
        if not self._recording:
            return ""
        active_mods = mods if mods is not None else Win32Helper.get_pressed_modifiers()

        if keycode == 27 or keysym.lower() == "escape":
            if not active_mods:
                self.stop_recording()
                return "break"

        key_name = vk_to_key_name(keycode, keysym)
        if key_name is None:
            if active_mods:
                prefix = "+".join(format_hotkey_display(m) for m in active_mods)
                self.box.configure(text=f"{prefix} + ...")
            return "break"

        candidate = "+".join(active_mods + [key_name]) if active_mods else key_name
        if validate_hotkey_expr(candidate):
            self._value = candidate
            self.stop_recording()
        else:
            self.box.configure(text="지원되지 않는 키 (다시 입력)")
        return "break"

    def _on_key_press(self, event: tk.Event) -> str:
        if not self._recording:
            return ""
        mods = Win32Helper.get_pressed_modifiers(getattr(event, "state", 0))
        return self.process_key_event(int(event.keycode), str(event.keysym), mods=mods)

    def _on_key_release(self, event: tk.Event) -> str:
        if not self._recording:
            return ""
        mods = Win32Helper.get_pressed_modifiers(getattr(event, "state", 0))
        if mods:
            prefix = "+".join(format_hotkey_display(m) for m in mods)
            self.box.configure(text=f"{prefix} + ...")
        else:
            self.box.configure(text="키 조합 입력... (ESC 취소)")
        return "break"


class SettingsWindow(tk.Toplevel):

    def __init__(self, master: tk.Misc, app_controller: "ScreenshotApp") -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.title("Bubblin' Capture 설정")
        self.resizable(False, False)
        self.configure(bg="#F8FAFC", padx=14, pady=12)
        apply_window_icon(self)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._init_ui()
        self.load_from_settings()
        self.withdraw()

    def _init_ui(self) -> None:
        hk_frame = tk.LabelFrame(
            self,
            text="단축키 설정 (입력칸 클릭 후 키보드를 직접 누르세요)",
            bg="#FFFFFF",
            padx=10,
            pady=8,
            font=make_font(10, bold=True),
        )
        hk_frame.pack(fill=tk.X, pady=(0, 8))

        tk.Label(hk_frame, text="캡처 시작 단축키:", bg="#FFFFFF", font=make_font(9)).grid(
            row=0, column=0, sticky=tk.W, pady=4
        )
        self.rec_hotkey = HotkeyRecorderField(
            hk_frame, "ctrl+alt+c", on_start_record=self._on_recorder_started
        )
        self.rec_hotkey.grid(row=0, column=1, padx=6, pady=4, sticky=tk.W)

        tk.Label(hk_frame, text="최근 캡처 재소환:", bg="#FFFFFF", font=make_font(9)).grid(
            row=1, column=0, sticky=tk.W, pady=4
        )
        self.rec_recent = HotkeyRecorderField(
            hk_frame, "ctrl+f2", on_start_record=self._on_recorder_started
        )
        self.rec_recent.grid(row=1, column=1, padx=6, pady=4, sticky=tk.W)

        self.rec_ocr: Optional[HotkeyRecorderField] = None
        hint_row = 2
        if is_ocr_available():
            tk.Label(hk_frame, text="글자 추출(OCR):", bg="#FFFFFF", font=make_font(9)).grid(
                row=2, column=0, sticky=tk.W, pady=4
            )
            self.rec_ocr = HotkeyRecorderField(
                hk_frame, "ctrl+alt+t", on_start_record=self._on_recorder_started
            )
            self.rec_ocr.grid(row=2, column=1, padx=6, pady=4, sticky=tk.W)
            hint_row = 3

        tk.Label(
            hk_frame,
            text="※ 입력칸이나 [키 입력] 클릭 후 원하는 키 조합(예: Ctrl+Shift+S, F9)을 누르세요.",
            bg="#FFFFFF",
            fg="#64748B",
            font=make_font(8),
        ).grid(row=hint_row, column=0, columnspan=2, sticky=tk.W, pady=(2, 0))

        sv_frame = tk.LabelFrame(
            self, text="저장 설정", bg="#FFFFFF", padx=10, pady=8, font=make_font(10, bold=True)
        )
        sv_frame.pack(fill=tk.X, pady=(0, 8))

        self.var_dir = tk.StringVar()
        self.var_prefix = tk.StringVar()
        self.var_fmt = tk.StringVar(value="png")
        self.var_naming = tk.StringVar(value="timestamp")

        dir_row = tk.Frame(sv_frame, bg="#FFFFFF")
        dir_row.pack(fill=tk.X, pady=3)
        tk.Label(dir_row, text="저장 폴더:", bg="#FFFFFF", width=11, anchor=tk.W, font=make_font(9)).pack(side=tk.LEFT)
        tk.Entry(dir_row, textvariable=self.var_dir, width=28, font=make_font(9)).pack(side=tk.LEFT, padx=4)
        tk.Button(dir_row, text="폴더 선택", command=self._browse_folder, font=make_font(9)).pack(side=tk.LEFT)

        pre_row = tk.Frame(sv_frame, bg="#FFFFFF")
        pre_row.pack(fill=tk.X, pady=3)
        tk.Label(pre_row, text="파일 접두사:", bg="#FFFFFF", width=11, anchor=tk.W, font=make_font(9)).pack(side=tk.LEFT)
        tk.Entry(pre_row, textvariable=self.var_prefix, width=28, font=make_font(9)).pack(side=tk.LEFT, padx=4)

        fmt_row = tk.Frame(sv_frame, bg="#FFFFFF")
        fmt_row.pack(fill=tk.X, pady=3)
        tk.Label(fmt_row, text="파일 확장자:", bg="#FFFFFF", width=11, anchor=tk.W, font=make_font(9)).pack(side=tk.LEFT)
        for val, lbl in (("png", ".png"), ("jpg", ".jpg"), ("bmp", ".bmp")):
            tk.Radiobutton(
                fmt_row, text=lbl, variable=self.var_fmt, value=val, bg="#FFFFFF", font=make_font(9)
            ).pack(side=tk.LEFT, padx=4)

        nm_row = tk.Frame(sv_frame, bg="#FFFFFF")
        nm_row.pack(fill=tk.X, pady=3)
        tk.Label(nm_row, text="파일명 규칙:", bg="#FFFFFF", width=11, anchor=tk.W, font=make_font(9)).pack(side=tk.LEFT)
        tk.Radiobutton(
            nm_row, text="타임스탬프", variable=self.var_naming, value="timestamp", bg="#FFFFFF", font=make_font(9)
        ).pack(side=tk.LEFT, padx=4)
        tk.Radiobutton(
            nm_row, text="순번 (1, 2...)", variable=self.var_naming, value="numeric", bg="#FFFFFF", font=make_font(9)
        ).pack(side=tk.LEFT, padx=4)

        op_frame = tk.LabelFrame(
            self, text="캡처 및 편의 옵션", bg="#FFFFFF", padx=10, pady=8, font=make_font(10, bold=True)
        )
        op_frame.pack(fill=tk.X, pady=(0, 10))

        self.var_right = tk.StringVar(value="save")
        self.var_auto_copy = tk.BooleanVar(value=True)
        self.var_auto_border = tk.BooleanVar(value=False)
        self.var_show_notice = tk.BooleanVar(value=True)

        tk.Label(op_frame, text="우클릭 드래그 동작:", bg="#FFFFFF", font=make_font(9, bold=True)).pack(anchor=tk.W)
        tk.Radiobutton(
            op_frame, text="플로팅 없이 파일 저장 + 클립보드 복사",
            variable=self.var_right, value="save", bg="#FFFFFF", font=make_font(9)
        ).pack(anchor=tk.W)
        tk.Radiobutton(
            op_frame, text="플로팅 없이 클립보드 복사만 수행",
            variable=self.var_right, value="copy", bg="#FFFFFF", font=make_font(9)
        ).pack(anchor=tk.W)

        tk.Checkbutton(
            op_frame, text="캡처 시 클립보드 자동 복사", variable=self.var_auto_copy, bg="#FFFFFF", font=make_font(9)
        ).pack(anchor=tk.W, pady=(4, 0))
        tk.Checkbutton(
            op_frame, text="저장 시 1px 회색 테두리 자동 추가", variable=self.var_auto_border, bg="#FFFFFF", font=make_font(9)
        ).pack(anchor=tk.W)
        tk.Checkbutton(
            op_frame, text="트레이 알림 표시", variable=self.var_show_notice, bg="#FFFFFF", font=make_font(9)
        ).pack(anchor=tk.W)

        tk.Button(
            self, text="설정 저장", command=self._apply_and_save,
            bg="#0284C7", fg="#FFFFFF", font=make_font(10, bold=True), pady=6, cursor="hand2"
        ).pack(fill=tk.X)

    def _on_recorder_started(self, active: HotkeyRecorderField) -> None:
        for rec in (self.rec_hotkey, self.rec_recent, self.rec_ocr):
            if rec is not None and rec is not active:
                rec.stop_recording()

    def _on_close(self) -> None:
        self.rec_hotkey.stop_recording()
        self.rec_recent.stop_recording()
        if self.rec_ocr is not None:
            self.rec_ocr.stop_recording()
        self.withdraw()
        if not self.app_controller.headless_test:
            self.app_controller.register_hotkeys()

    def load_from_settings(self) -> None:
        s = self.app_controller.settings
        self.rec_hotkey.set_value(str(s.get("hotkey", "ctrl+alt+c")))
        self.rec_recent.set_value(str(s.get("recent_hotkey", "ctrl+f2")))
        if self.rec_ocr is not None:
            self.rec_ocr.set_value(str(s.get("ocr_hotkey", "ctrl+alt+t")))
        self.var_dir.set(str(s.get("save_dir", "~/Desktop")))
        self.var_prefix.set(str(s.get("file_prefix", "screenshot")))
        fmt = str(s.get("file_format", "png")).lower()
        self.var_fmt.set(fmt if fmt in ("png", "jpg", "bmp") else "png")
        self.var_naming.set(
            "numeric" if str(s.get("name_format", "timestamp")).lower() == "numeric" else "timestamp"
        )
        self.var_right.set(
            "copy" if str(s.get("right_click_action", "save")).lower() == "copy" else "save"
        )
        self.var_auto_copy.set(bool(s.get("auto_copy", True)))
        self.var_auto_border.set(bool(s.get("auto_border", False)))
        self.var_show_notice.set(bool(s.get("show_notice", True)))

    def _browse_folder(self) -> None:
        start_dir = ImageSaver.resolve_save_dir(self.var_dir.get())
        folder = filedialog.askdirectory(parent=self, title="저장 폴더 선택", initialdir=start_dir)
        if folder:
            self.var_dir.set(folder)

    def _apply_and_save(self) -> None:
        self.rec_hotkey.stop_recording()
        self.rec_recent.stop_recording()
        if self.rec_ocr is not None:
            self.rec_ocr.stop_recording()
        hk = self.rec_hotkey.get_value().strip() or "ctrl+alt+c"
        rhk = self.rec_recent.get_value().strip() or "ctrl+f2"
        ohk = (
            self.rec_ocr.get_value().strip() or "ctrl+alt+t"
            if self.rec_ocr is not None
            else str(self.app_controller.settings.get("ocr_hotkey", "ctrl+alt+t"))
        )
        if self.rec_ocr is not None:
            if (
                not validate_hotkey_expr(hk)
                or not validate_hotkey_expr(rhk)
                or not validate_hotkey_expr(ohk)
            ):
                messagebox.showwarning(
                    "단축키 형식 오류",
                    "유효한 단축키를 입력해주세요.",
                    parent=self,
                )
                return
            if len({hk.lower(), rhk.lower(), ohk.lower()}) < 3:
                messagebox.showwarning(
                    "단축키 중복",
                    "캡처 · 최근 재소환 · OCR 단축키는 서로 다르게 지정해주세요.",
                    parent=self,
                )
                return
        else:
            if not validate_hotkey_expr(hk) or not validate_hotkey_expr(rhk):
                messagebox.showwarning(
                    "단축키 형식 오류",
                    "유효한 단축키를 입력해주세요.",
                    parent=self,
                )
                return
            if hk.lower() == rhk.lower():
                messagebox.showwarning(
                    "단축키 중복",
                    "캡처 단축키와 최근 재소환 단축키는 서로 다르게 지정해주세요.",
                    parent=self,
                )
                return

        clean_prefix = sanitize_prefix(self.var_prefix.get())
        self.var_prefix.set(clean_prefix)
        payload: Dict[str, object] = {
            "hotkey": hk.lower(),
            "recent_hotkey": rhk.lower(),
            "save_dir": self.var_dir.get().strip() or "~/Desktop",
            "file_prefix": clean_prefix,
            "file_format": self.var_fmt.get(),
            "name_format": self.var_naming.get(),
            "right_click_action": self.var_right.get(),
            "auto_copy": self.var_auto_copy.get(),
            "auto_border": self.var_auto_border.get(),
            "show_notice": self.var_show_notice.get(),
        }
        if self.rec_ocr is not None:
            payload["ocr_hotkey"] = ohk.lower()
        self.app_controller.update_settings(payload)
        messagebox.showinfo("설정 저장", "설정이 저장되었으며 단축키가 즉시 반영되었습니다.", parent=self)
        self.withdraw()


class SessionGalleryWindow(tk.Toplevel):

    def __init__(self, master: tk.Misc, app_controller: "ScreenshotApp") -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.title("Bubblin' Capture — 임시 캡처 갤러리 (종료 시 자동 초기화)")
        self.geometry("760x560")
        self.minsize(560, 420)
        self.configure(bg="#F8FAFC")
        apply_window_icon(self)
        self.protocol("WM_DELETE_WINDOW", self.withdraw)

        self._thumb_refs: List[ImageTk.PhotoImage] = []

        hdr = tk.Frame(self, bg="#0F172A", padx=14, pady=10)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="임시 캡처 갤러리",
            bg="#0F172A",
            fg="#F59E0B",
            font=make_font(12, bold=True),
        ).pack(side=tk.LEFT)
        self.count_var = tk.StringVar(value="")
        tk.Label(
            hdr,
            textvariable=self.count_var,
            bg="#0F172A",
            fg="#CBD5E1",
            font=make_font(9),
        ).pack(side=tk.LEFT, padx=(12, 0))
        tk.Button(
            hdr,
            text="전체 비우기",
            command=self._on_clear_all,
            bg="#DC2626",
            fg="#FFFFFF",
            font=make_font(9, bold=True),
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        body = tk.Frame(self, bg="#F8FAFC")
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.canvas = tk.Canvas(body, bg="#F8FAFC", highlightthickness=0)
        self.vbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.vbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.grid_frame = tk.Frame(self.canvas, bg="#F8FAFC")
        self._win_id = self.canvas.create_window((0, 0), window=self.grid_frame, anchor=tk.NW)
        self.grid_frame.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self._win_id, width=e.width),
        )
        self.canvas.bind("<Enter>", lambda _e: self.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda _e: self.unbind_all("<MouseWheel>"))

        self.bind("<Escape>", lambda _e: self.withdraw())
        self.refresh_gallery()

    def _on_wheel(self, event: tk.Event) -> None:
        if self.winfo_exists() and self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_clear_all(self) -> None:
        if not self.app_controller.session_gallery:
            return
        if messagebox.askyesno(
            "임시 갤러리 비우기",
            "임시 보관 중인 캡처 이미지 목록을 모두 지우시겠습니까?",
            parent=self,
        ):
            self.app_controller.clear_session_gallery()

    def refresh_gallery(self) -> None:
        for child in self.grid_frame.winfo_children():
            child.destroy()
        self._thumb_refs.clear()

        items = self.app_controller.session_gallery
        self.count_var.set(f"보관 중 {len(items)}장 · 프로그램 종료 전까지 임시 유지")

        empty_msg = (
            "이번 실행에서 캡처한 이미지가 아직 없습니다.\n캡처·편집·OCR을 실행하면 여기에 자동으로 쌓여 언제든 다시 꺼낼 수 있습니다."
            if is_ocr_available()
            else "이번 실행에서 캡처한 이미지가 아직 없습니다.\n캡처·편집을 실행하면 여기에 자동으로 쌓여 언제든 다시 꺼낼 수 있습니다."
        )
        if not items:
            tk.Label(
                self.grid_frame,
                text=empty_msg,
                bg="#F8FAFC",
                fg="#64748B",
                font=make_font(10),
                justify=tk.CENTER,
                pady=80,
            ).pack(fill=tk.BOTH, expand=True)
            return

        for col in range(3):
            self.grid_frame.grid_columnconfigure(col, weight=1, uniform="gcol")

        for idx, item in enumerate(items):
            r = idx // 3
            c = idx % 3
            card = tk.Frame(
                self.grid_frame,
                bg="#FFFFFF",
                highlightbackground="#CBD5E1",
                highlightthickness=1,
                padx=8,
                pady=8,
            )
            card.grid(row=r, column=c, sticky="nsew", padx=5, pady=5)

            pil_img: Image.Image = item["pil"]
            thumb = pil_img.convert("RGBA").copy()
            thumb.thumbnail((200, 120), Image.Resampling.LANCZOS)
            bg_box = Image.new("RGB", (200, 120), (241, 245, 249))
            ox = (200 - thumb.width) // 2
            oy = (120 - thumb.height) // 2
            bg_box.paste(thumb, (ox, oy), thumb)
            tk_thumb = ImageTk.PhotoImage(bg_box, master=self)
            self._thumb_refs.append(tk_thumb)

            img_lbl = tk.Label(card, image=tk_thumb, bg="#F1F5F9", cursor="hand2", bd=0)
            img_lbl.pack(fill=tk.X)
            img_lbl.bind("<Button-1>", lambda _e, im=pil_img, md=str(item["mode"]): self._pin_item(im, md))

            iw, ih = item["size"]
            ocr_tag = " · OCR" if item.get("ocr_text") else ""
            meta = f"#{item['id']} · {item['mode']}{ocr_tag}\n{iw}x{ih} · {item['time']}"
            tk.Label(
                card,
                text=meta,
                bg="#FFFFFF",
                fg="#334155",
                font=make_font(8),
                justify=tk.LEFT,
                anchor=tk.W,
            ).pack(fill=tk.X, pady=(6, 6))

            act_row = tk.Frame(card, bg="#FFFFFF")
            act_row.pack(fill=tk.X)
            card_btns = [
                ("띄우기", "#0284C7", lambda im=pil_img, md=str(item["mode"]): self._pin_item(im, md)),
                ("복사", "#334155", lambda im=pil_img: self._copy_item(im)),
            ]
            if is_ocr_available():
                card_btns.append(
                    ("OCR", "#0D9488", lambda im=pil_img: self.app_controller.handle_ocr_pil(im, open_dialog=True))
                )
            card_btns.extend(
                [
                    ("저장", "#475569", lambda im=pil_img: self._save_item(im)),
                    ("삭제", "#F43F5E", lambda iid=int(item["id"]): self.app_controller.remove_gallery_item(iid)),
                ]
            )
            for btxt, bbg, bcmd in card_btns:
                tk.Button(
                    act_row,
                    text=btxt,
                    command=bcmd,
                    bg=bbg,
                    fg="#FFFFFF",
                    font=make_font(8, bold=True),
                    bd=0,
                    padx=5,
                    pady=3,
                    cursor="hand2",
                ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

    def _pin_item(self, pil_img: Image.Image, mode: str) -> None:
        self.app_controller.spawn_floating_image(
            pil_img.copy(), 0, 0, align_center=True, capture_mode=mode
        )

    def _copy_item(self, pil_img: Image.Image) -> None:
        ImageSaver.copy_to_clipboard(pil_img)
        self.app_controller.notify("클립보드 복사", "임시 갤러리 이미지를 복사했습니다.")

    def _save_item(self, pil_img: Image.Image) -> None:
        try:
            saved = ImageSaver.save_as(self, pil_img, self.app_controller.settings)
            if saved:
                self.app_controller.record_to_db(
                    mode="갤러리 저장", action="다른 이름 저장", pil_img=pil_img, saved_path=saved
                )
                self.app_controller.notify("이미지 저장됨", os.path.basename(saved))
        except Exception as exc:
            messagebox.showwarning("저장 오류", str(exc), parent=self)


class ControlBarWindow(tk.Toplevel):

    def __init__(self, master: tk.Misc, app_controller: "ScreenshotApp") -> None:
        super().__init__(master)
        self.app_controller = app_controller
        self.title("Bubblin' Capture")
        self.attributes("-topmost", True)
        self.resizable(False, False)
        self.configure(bg="#0F172A")
        apply_window_icon(self)
        self.protocol("WM_DELETE_WINDOW", self._hide_to_tray)

        outer = tk.Frame(self, bg="#0F172A", padx=12, pady=10)
        outer.pack(fill=tk.BOTH, expand=True)

        hdr = tk.Frame(outer, bg="#0F172A")
        hdr.pack(fill=tk.X, pady=(0, 8))
        self._hdr_logo_img: Optional[ImageTk.PhotoImage] = None
        logo_cand = os.path.join(RESOURCE_DIR, "new icon.png")
        if not os.path.isfile(logo_cand):
            logo_cand = os.path.join(RESOURCE_DIR, "BubblinCapture.ico")
        if os.path.isfile(logo_cand):
            try:
                logo_pil = Image.open(logo_cand).convert("RGBA").resize((22, 22), Image.Resampling.LANCZOS)
                self._hdr_logo_img = ImageTk.PhotoImage(logo_pil, master=self)
                tk.Label(hdr, image=self._hdr_logo_img, bg="#0F172A", bd=0).pack(side=tk.LEFT, padx=(0, 6))
            except Exception:
                pass
        tk.Label(
            hdr, text="Bubblin' Capture", bg="#0F172A", fg="#38BDF8", font=make_font(12, bold=True)
        ).pack(side=tk.LEFT)
        self.lbl_badge = tk.Label(
            hdr, text="", bg="#1E293B", fg="#CBD5E1", font=make_font(8), padx=8, pady=3
        )
        self.lbl_badge.pack(side=tk.RIGHT)

        cap_card = tk.Frame(
            outer, bg="#1E293B", highlightbackground="#334155", highlightthickness=1, padx=8, pady=8
        )
        cap_card.pack(fill=tk.X, pady=(0, 8))
        for col in range(2):
            cap_card.grid_columnconfigure(col, weight=1, uniform="capcol")

        self.btn_capture = self._make_btn(
            cap_card, "", app_controller.start_capture_mode, "#0284C7", "#0369A1", "#FFFFFF", bold=True, pady=7
        )
        self.btn_capture.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        mode_specs = [
            ("창 캡처 (W)", app_controller.start_window_capture),
            ("모니터 캡처 (S)", app_controller.start_monitor_capture),
        ]
        for idx, (lbl, cmd) in enumerate(mode_specs):
            b = self._make_btn(cap_card, lbl, cmd, "#334155", "#475569", "#F8FAFC")
            b.grid(row=1, column=idx, sticky="ew", padx=(0 if idx == 0 else 3, 3 if idx == 0 else 0))

        self.btn_ocr: Optional[tk.Button] = None
        if is_ocr_available():
            self.btn_ocr = self._make_btn(
                cap_card, "", app_controller.start_ocr_capture, "#0D9488", "#0F766E", "#FFFFFF", bold=True, pady=6
            )
            self.btn_ocr.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        util_grid = tk.Frame(outer, bg="#0F172A")
        util_grid.pack(fill=tk.X)
        for col in range(3):
            util_grid.grid_columnconfigure(col, weight=1, uniform="utilcol")

        self.btn_gallery = self._make_btn(
            util_grid,
            "임시 갤러리 (0)",
            app_controller.show_session_gallery,
            "#D97706",
            "#B45309",
            "#FFFFFF",
            bold=True,
        )
        btn_stats = self._make_btn(
            util_grid,
            "통계 · DB",
            lambda: app_controller.show_analytics_dialog(app_controller.last_captured_pil),
            "#0D9488",
            "#0F766E",
            "#FFFFFF",
            bold=True,
        )
        btn_studio = self._make_btn(
            util_grid,
            "스튜디오",
            lambda: app_controller.open_in_tk_studio(app_controller.last_captured_pil),
            "#4F46E5",
            "#4338CA",
            "#FFFFFF",
            bold=True,
        )
        self.btn_recent = self._make_btn(
            util_grid, "", app_controller.show_recent_capture, "#1E293B", "#334155", "#E2E8F0"
        )
        btn_folder = self._make_btn(
            util_grid, "저장 폴더", app_controller.open_save_folder, "#1E293B", "#334155", "#CBD5E1"
        )
        btn_settings = self._make_btn(
            util_grid, "환경 설정", app_controller.show_settings, "#1E293B", "#334155", "#CBD5E1"
        )
        btn_hide = self._make_btn(
            util_grid, "트레이로 숨기기", self._hide_to_tray, "#334155", "#475569", "#E2E8F0"
        )

        grid_buttons = [
            (self.btn_gallery, 0, 0),
            (btn_stats, 0, 1),
            (btn_studio, 0, 2),
            (self.btn_recent, 1, 0),
            (btn_folder, 1, 1),
            (btn_settings, 1, 2),
        ]
        for btn, r, c in grid_buttons:
            pad_l = 0 if c == 0 else 3
            pad_r = 0 if c == 2 else 3
            pad_b = 5 if r == 0 else 0
            btn.grid(row=r, column=c, sticky="ew", padx=(pad_l, pad_r), pady=(0, pad_b))
        btn_hide.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(5, 0))

        self.refresh_hotkey_labels()
        self.refresh_gallery_badge()
        self.update_idletasks()
        ax, ay, aw, ah = Win32Helper.get_monitor_at(100, 100)["work"]
        w = max(320, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        self.geometry(fmt_geom(w, h, ax + aw - w - 20, ay + ah - h - 20))

    @staticmethod
    def _make_btn(
        parent: tk.Misc,
        text: str,
        command,
        bg: str,
        hover_bg: str,
        fg: str,
        bold: bool = False,
        pady: int = 5,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            font=make_font(9, bold=bold),
            bd=0,
            padx=8,
            pady=pady,
            cursor="hand2",
        )
        btn.bind("<Enter>", lambda _e, b=btn, hb=hover_bg: b.configure(bg=hb))
        btn.bind("<Leave>", lambda _e, b=btn, ob=bg: b.configure(bg=ob))
        return btn

    def refresh_hotkey_labels(self) -> None:
        hk_disp = format_hotkey_display(str(self.app_controller.settings.get("hotkey", "ctrl+alt+c")))
        rhk_disp = format_hotkey_display(
            str(self.app_controller.settings.get("recent_hotkey", "ctrl+f2"))
        )
        self.btn_capture.configure(text=f"영역 캡처 시작 ({hk_disp})")
        self.btn_recent.configure(text=f"최근 ({rhk_disp})")
        if self.btn_ocr is not None:
            ohk_disp = format_hotkey_display(
                str(self.app_controller.settings.get("ocr_hotkey", "ctrl+alt+t"))
            )
            self.lbl_badge.configure(text=f"캡처 {hk_disp} · OCR {ohk_disp}")
            self.btn_ocr.configure(text=f"글자 추출 OCR ({ohk_disp})")
        else:
            self.lbl_badge.configure(text=f"캡처 {hk_disp} · 최근 {rhk_disp}")

    def refresh_gallery_badge(self) -> None:
        cnt = len(self.app_controller.session_gallery)
        self.btn_gallery.configure(text=f"임시 갤러리 ({cnt})")

    def _hide_to_tray(self) -> None:
        self.withdraw()
        hk_disp = format_hotkey_display(str(self.app_controller.settings.get("hotkey", "ctrl+alt+c")))
        self.app_controller.notify(
            "Bubblin' Capture 트레이 상주",
            f"단축키({hk_disp}) 또는 트레이 아이콘으로 다시 열 수 있습니다.",
        )


class ScreenshotApp:

    MAX_SESSION_GALLERY = 50

    def __init__(self, root: tk.Tk, headless_test: bool = False) -> None:
        self.root = root
        self.headless_test = headless_test
        load_ui_fonts(self.root)
        self.root.withdraw()

        self.settings_path = os.path.join(APP_DATA_DIR, "settings.json")
        self.history_db = CaptureHistoryDB(os.path.join(APP_DATA_DIR, "capture_history.db"))
        self.settings: Dict[str, object] = dict(DEFAULT_SETTINGS)
        self.last_captured_pil: Optional[Image.Image] = None
        self.session_gallery: List[Dict[str, object]] = []
        self._gallery_seq = 0
        self.gallery_window: Optional[SessionGalleryWindow] = None
        self.active_overlay: Optional[tk.Toplevel] = None
        self.floating_windows: List[FloatingImageWindow] = []

        self._cmd_queue: "queue.Queue[str]" = queue.Queue()
        self.tray_icon: Optional[pystray.Icon] = None

        self.load_settings()
        self.settings_window = SettingsWindow(self.root, self)
        self.control_bar = ControlBarWindow(self.root, self)
        if headless_test:
            self.control_bar.withdraw()
        else:
            self._setup_tray()
            self.register_hotkeys()
            self.root.after(40, self._poll_queue)

    def _load_tray_pil_icon(self) -> Image.Image:
        cands = [
            os.path.join(RESOURCE_DIR, str(self.settings.get("icon_path", "BubblinCapture.ico"))),
            os.path.join(RESOURCE_DIR, "new icon.png"),
            os.path.join(RESOURCE_DIR, "BubblinCapture.ico"),
        ]
        for ico_path in cands:
            if os.path.isfile(ico_path):
                try:
                    return Image.open(ico_path).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                except Exception:
                    pass
        return Image.new("RGBA", (64, 64), (13, 148, 136, 255))

    def _setup_tray(self) -> None:
        menu_items = [
            pystray.MenuItem("컨트롤 바 열기", lambda _i, _m: self._cmd_queue.put("show_bar"), default=True),
            pystray.MenuItem("캡처 시작", lambda _i, _m: self._cmd_queue.put("capture")),
        ]
        if is_ocr_available():
            menu_items.append(
                pystray.MenuItem("글자 추출 캡처 (OCR)", lambda _i, _m: self._cmd_queue.put("ocr"))
            )
        menu_items.extend(
            [
                pystray.MenuItem("창 선택 캡처", lambda _i, _m: self._cmd_queue.put("window")),
                pystray.MenuItem("모니터 캡처", lambda _i, _m: self._cmd_queue.put("monitor")),
                pystray.MenuItem("최근 캡처 띄우기", lambda _i, _m: self._cmd_queue.put("recent")),
                pystray.MenuItem("임시 캡처 갤러리 열기", lambda _i, _m: self._cmd_queue.put("gallery")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("캡처 통계 및 DB 이력", lambda _i, _m: self._cmd_queue.put("analytics")),
                pystray.MenuItem("미니 스튜디오 열기", lambda _i, _m: self._cmd_queue.put("studio")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("저장 폴더 열기", lambda _i, _m: self._cmd_queue.put("open_dir")),
                pystray.MenuItem("설정 (Settings)", lambda _i, _m: self._cmd_queue.put("settings")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("종료 (Exit)", lambda _i, _m: self._cmd_queue.put("exit")),
            ]
        )
        menu = pystray.Menu(*menu_items)
        hk_disp = format_hotkey_display(str(self.settings.get("hotkey", "ctrl+alt+c")))
        self.tray_icon = pystray.Icon(
            "BubblinCapture", self._load_tray_pil_icon(), f"Bubblin' Capture ({hk_disp})", menu
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _poll_queue(self) -> None:
        try:
            while True:
                cmd = self._cmd_queue.get_nowait()
                if cmd == "capture":
                    self.start_capture_mode()
                elif cmd == "ocr":
                    self.start_ocr_capture()
                elif cmd == "window":
                    self.start_window_capture()
                elif cmd == "monitor":
                    self.start_monitor_capture()
                elif cmd == "recent":
                    self.show_recent_capture()
                elif cmd == "gallery":
                    self.show_session_gallery()
                elif cmd == "analytics":
                    self.show_analytics_dialog(self.last_captured_pil)
                elif cmd == "studio":
                    self.open_in_tk_studio(self.last_captured_pil)
                elif cmd == "open_dir":
                    self.open_save_folder()
                elif cmd == "settings":
                    self.show_settings()
                elif cmd == "show_bar":
                    self.control_bar.deiconify()
                    self.control_bar.lift()
                elif cmd == "exit":
                    self.exit_application()
                    return
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(40, self._poll_queue)

    def load_settings(self) -> None:
        if not os.path.exists(self.settings_path):
            return
        try:
            with open(self.settings_path, "r", encoding="utf-8") as fp:
                loaded = json.load(fp)
            if isinstance(loaded, dict):
                self.settings.update(loaded)
            if self.settings.get("icon_path") in (None, "", "SCOP.ico"):
                self.settings["icon_path"] = "BubblinCapture.ico"
        except Exception as exc:
            messagebox.showwarning("Settings Error", f"설정 로드 실패: {exc}")

    def save_settings(self) -> None:
        try:
            with open(self.settings_path, "w", encoding="utf-8") as fp:
                json.dump(self.settings, fp, indent=4, ensure_ascii=False)
        except Exception as exc:
            messagebox.showwarning("Settings Error", f"설정 저장 실패: {exc}")

    def update_settings(self, updated: Dict[str, object]) -> None:
        self.settings.update(updated)
        if hasattr(self, "control_bar") and self.control_bar.winfo_exists():
            self.control_bar.refresh_hotkey_labels()
        if self.tray_icon is not None:
            hk_disp = format_hotkey_display(str(self.settings.get("hotkey", "ctrl+alt+c")))
            self.tray_icon.title = f"Bubblin' Capture ({hk_disp})"
        if not self.headless_test:
            self.register_hotkeys()
        self.save_settings()

    def register_hotkeys(self) -> None:
        try:
            keyboard.unhook_all()
            capture_hk = str(self.settings.get("hotkey", "ctrl+alt+c")).strip()
            if capture_hk and validate_hotkey_expr(capture_hk):
                keyboard.add_hotkey(capture_hk, lambda: self._cmd_queue.put("capture"))
            recent_hk = str(self.settings.get("recent_hotkey", "ctrl+f2")).strip()
            if recent_hk and validate_hotkey_expr(recent_hk):
                keyboard.add_hotkey(recent_hk, lambda: self._cmd_queue.put("recent"))
            if is_ocr_available():
                ocr_hk = str(self.settings.get("ocr_hotkey", "ctrl+alt+t")).strip()
                if ocr_hk and validate_hotkey_expr(ocr_hk):
                    keyboard.add_hotkey(ocr_hk, lambda: self._cmd_queue.put("ocr"))
        except Exception as exc:
            messagebox.showwarning("Hotkey Error", f"핫키 등록에 실패했습니다: {exc}")

    def notify(self, title: str, message: str) -> None:
        if self.settings.get("show_notice", True) and self.tray_icon is not None:
            try:
                self.tray_icon.notify(message, title)
            except Exception:
                pass

    def _editing_in_progress(self) -> bool:
        return any(fw.is_drawing_mode for fw in self.floating_windows if fw.winfo_exists())

    def record_to_db(
        self,
        mode: str,
        action: str,
        pil_img: Image.Image,
        effect: str = "원본",
        saved_path: str = "",
    ) -> None:
        try:
            self.history_db.record_capture(
                mode=mode,
                action=action,
                pil_img=pil_img,
                effect=effect,
                saved_path=saved_path,
            )
        except Exception:
            pass

    def add_to_session_gallery(
        self, pil_img: Image.Image, mode: str, ocr_text: str = ""
    ) -> Dict[str, object]:
        self._gallery_seq += 1
        entry: Dict[str, object] = {
            "id": self._gallery_seq,
            "time": datetime.now().strftime("%H:%M:%S"),
            "mode": mode,
            "pil": pil_img.convert("RGBA").copy(),
            "size": pil_img.size,
            "ocr_text": ocr_text,
        }
        self.session_gallery.insert(0, entry)
        if len(self.session_gallery) > self.MAX_SESSION_GALLERY:
            self.session_gallery = self.session_gallery[: self.MAX_SESSION_GALLERY]
        self.last_captured_pil = pil_img.copy()
        if hasattr(self, "control_bar") and self.control_bar.winfo_exists():
            self.control_bar.refresh_gallery_badge()
        if self.gallery_window is not None and self.gallery_window.winfo_exists():
            self.gallery_window.refresh_gallery()
        return entry

    def show_session_gallery(self) -> SessionGalleryWindow:
        if self.gallery_window is None or not self.gallery_window.winfo_exists():
            self.gallery_window = SessionGalleryWindow(self.root, self)
        else:
            self.gallery_window.refresh_gallery()
            self.gallery_window.deiconify()
        self.gallery_window.lift()
        self.gallery_window.focus_force()
        return self.gallery_window

    def remove_gallery_item(self, item_id: int) -> None:
        self.session_gallery = [it for it in self.session_gallery if it.get("id") != item_id]
        if hasattr(self, "control_bar") and self.control_bar.winfo_exists():
            self.control_bar.refresh_gallery_badge()
        if self.gallery_window is not None and self.gallery_window.winfo_exists():
            self.gallery_window.refresh_gallery()

    def clear_session_gallery(self) -> None:
        self.session_gallery.clear()
        if hasattr(self, "control_bar") and self.control_bar.winfo_exists():
            self.control_bar.refresh_gallery_badge()
        if self.gallery_window is not None and self.gallery_window.winfo_exists():
            self.gallery_window.refresh_gallery()

    def show_analytics_dialog(self, target_pil: Optional[Image.Image] = None) -> None:
        win = AnalyticsWindow(self.root, self.history_db, target_pil=target_pil)
        win.lift()
        win.focus_force()

    def open_in_tk_studio(self, target_pil: Optional[Image.Image] = None) -> None:
        open_studio_toplevel(self.root, initial_pil=target_pil)

    def start_capture_mode(self) -> None:
        if self._editing_in_progress():
            self.notify("안내", "편집 모드를 먼저 종료해주세요.")
            return
        if self.active_overlay is not None and self.active_overlay.winfo_exists():
            self.active_overlay.close_overlay()
        pil_img, vrect = Win32Helper.grab_virtual_screen()
        self.active_overlay = CaptureOverlay(self.root, self, pil_img, vrect, ocr_mode=False)

    def start_ocr_capture(self) -> None:
        if not is_ocr_available():
            return
        if self._editing_in_progress():
            self.notify("안내", "편집 모드를 먼저 종료해주세요.")
            return
        if self.active_overlay is not None and self.active_overlay.winfo_exists():
            self.active_overlay.close_overlay()
        pil_img, vrect = Win32Helper.grab_virtual_screen()
        self.active_overlay = CaptureOverlay(self.root, self, pil_img, vrect, ocr_mode=True)

    def copy_text_to_clipboard(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            pass

    def handle_ocr_pil(self, pil_img: Image.Image, open_dialog: bool = True) -> None:
        if not is_ocr_available():
            return
        try:
            extracted = extract_text_from_pil(pil_img)
        except Exception as exc:
            messagebox.showwarning("OCR 오류", f"글자 추출 중 오류가 발생했습니다:\n{exc}")
            return

        if not extracted:
            self.notify("OCR 결과 없음", "선택한 영역에서 텍스트를 찾지 못했습니다.")
            if open_dialog:
                messagebox.showinfo(
                    "OCR 결과 없음",
                    "선택한 영역에서 인식된 텍스트가 없습니다.\n글자 주변 여백을 조금 더 넓혀 다시 시도해보세요.",
                )
            return

        self.add_to_session_gallery(pil_img, mode="OCR 추출", ocr_text=extracted)
        self.copy_text_to_clipboard(extracted)
        self.record_to_db(
            mode="OCR 추출",
            action="OCR 결과창" if open_dialog else "텍스트 즉시복사",
            pil_img=pil_img,
            effect=f"ocr_{len(extracted)}c",
        )
        preview = extracted.replace("\n", " ")[:40]
        self.notify("글자 추출 완료 (복사됨)", preview)
        if open_dialog:
            win = OcrResultWindow(self.root, self, extracted)
            win.lift()
            win.focus_force()

    def start_window_capture(self) -> None:
        if self.active_overlay is not None and self.active_overlay.winfo_exists():
            self.active_overlay.close_overlay()
        self.active_overlay = WindowSelectOverlay(self.root, self)

    def start_monitor_capture(self) -> None:
        if self.active_overlay is not None and self.active_overlay.winfo_exists():
            self.active_overlay.close_overlay()
        self.active_overlay = MonitorSelectOverlay(self.root, self)

    def handle_captured_pil(
        self,
        pil_img: Image.Image,
        gx: int,
        gy: int,
        is_right_click: bool,
        capture_mode: str = "영역 캡처",
    ) -> None:
        self.add_to_session_gallery(pil_img, mode=capture_mode)
        if self.settings.get("auto_copy", True) or is_right_click:
            ImageSaver.copy_to_clipboard(pil_img)

        if not is_right_click:
            self.record_to_db(mode=capture_mode, action="플로팅 핀", pil_img=pil_img)
            self.spawn_floating_image(
                pil_img, gx, gy, align_center=False, capture_mode=capture_mode
            )
            return

        if str(self.settings.get("right_click_action", "save")).lower() == "save":
            try:
                saved_path = ImageSaver.save(pil_img, self.settings)
                self.record_to_db(
                    mode=capture_mode,
                    action="즉시 저장",
                    pil_img=pil_img,
                    saved_path=saved_path,
                )
                self.notify("이미지 저장됨", os.path.basename(saved_path))
            except Exception as exc:
                messagebox.showwarning("저장 오류", str(exc))
        else:
            self.record_to_db(mode=capture_mode, action="클립보드 복사", pil_img=pil_img)
            self.notify("클립보드 복사", "캡처한 이미지를 클립보드에 복사했습니다.")

    def spawn_floating_image(
        self,
        pil_img: Image.Image,
        x: int,
        y: int,
        align_center: bool = False,
        capture_mode: str = "영역 캡처",
    ) -> FloatingImageWindow:
        fw = FloatingImageWindow(
            self.root, pil_img, x, y, self, align_center=align_center, capture_mode=capture_mode
        )
        self.floating_windows.append(fw)
        return fw

    def unregister_floating(self, fw: FloatingImageWindow) -> None:
        if fw in self.floating_windows:
            self.floating_windows.remove(fw)

    def close_all_floating(self) -> None:
        for fw in list(self.floating_windows):
            if fw.winfo_exists():
                fw.close_window()

    def show_recent_capture(self) -> None:
        if self.last_captured_pil is None:
            self.notify("최근 캡처 없음", "아직 캡처한 이미지가 없습니다.")
            return
        self.spawn_floating_image(
            self.last_captured_pil, 0, 0, align_center=True, capture_mode="재소환"
        )

    def open_save_folder(self) -> None:
        folder = ImageSaver.resolve_save_dir(str(self.settings.get("save_dir", "~/Desktop")))
        if sys.platform == "win32":
            os.startfile(folder)

    def show_settings(self) -> None:
        if not self.headless_test:
            try:
                keyboard.unhook_all()
            except Exception:
                pass
        self.settings_window.load_from_settings()
        self.settings_window.deiconify()
        self.settings_window.lift()
        self.settings_window.focus_force()

    def exit_application(self) -> None:
        if messagebox.askyesno("Exit", "Bubblin' Capture를 종료하시겠습니까?"):
            try:
                keyboard.unhook_all()
            except Exception:
                pass
            if self.tray_icon is not None:
                try:
                    self.tray_icon.stop()
                except Exception:
                    pass
            self.save_settings()
            self.root.destroy()


def run_self_test(marker_path: Optional[str] = None) -> int:
    import shutil
    import tempfile

    tmp_dir = tempfile.mkdtemp(prefix="bubblin_tk_test_")
    prev_data_dir = globals()["APP_DATA_DIR"]
    globals()["APP_DATA_DIR"] = tmp_dir
    try:
        assert validate_hotkey_expr("ctrl+alt+c")
        assert validate_hotkey_expr("ctrl+-")
        assert not validate_hotkey_expr("bad hotkey!")
        assert format_hotkey_display("ctrl+shift+s") == "Ctrl+Shift+S"
        assert format_hotkey_display("print_screen") == "PrtSc"
        assert vk_to_key_name(67, "??") == "c"
        assert vk_to_key_name(119, "") == "f8"
        assert sanitize_prefix("a/b:c*d") == "a_b_c_d"

        root = tk.Tk()
        app = ScreenshotApp(root, headless_test=True)
        sample = Image.new("RGBA", (140, 100), (40, 120, 210, 255))
        ImageDraw.Draw(sample).rectangle([20, 20, 90, 70], fill=(240, 80, 60, 255))

        app.settings_window.rec_hotkey.start_recording()
        app.settings_window.rec_hotkey.process_key_event(83, "??", mods=["ctrl", "shift"])
        assert app.settings_window.rec_hotkey.get_value() == "ctrl+shift+s"
        if is_ocr_available():
            assert app.settings_window.rec_ocr is not None
            assert app.control_bar.btn_ocr is not None
            app.settings_window.rec_ocr.start_recording()
            app.settings_window.rec_ocr.process_key_event(89, "??", mods=["ctrl", "alt"])
            assert app.settings_window.rec_ocr.get_value() == "ctrl+alt+y"
            app.update_settings({"hotkey": "ctrl+shift+x", "recent_hotkey": "alt+f3", "ocr_hotkey": "ctrl+alt+y"})
            assert "Ctrl+Shift+X" in str(app.control_bar.btn_capture.cget("text"))
            assert "Ctrl+Alt+Y" in str(app.control_bar.btn_ocr.cget("text"))
            assert "Alt+F3" in str(app.control_bar.btn_recent.cget("text"))
            assert "Ctrl+Shift+X" in str(app.control_bar.lbl_badge.cget("text"))

            from PIL import ImageFont as _PilImageFont
            ocr_img = Image.new("RGB", (420, 90), "white")
            ocr_draw = ImageDraw.Draw(ocr_img)
            font_cand = r"C:\Windows\Fonts\malgun.ttf"
            if os.path.isfile(font_cand):
                ocr_font = _PilImageFont.truetype(font_cand, 24)
                ocr_draw.text((20, 25), "Bubblin OCR 테스트 123", fill="black", font=ocr_font)
                extracted_txt = extract_text_from_pil(ocr_img)
                assert "123" in extracted_txt and ("OCR" in extracted_txt or "테스트" in extracted_txt), f"Unexpected OCR: {extracted_txt}"
            ocr_win = OcrResultWindow(root, app, "Bubblin OCR 테스트 123")
            assert "Bubblin OCR" in ocr_win._get_current_text()
            ocr_win.destroy()
        else:
            assert app.settings_window.rec_ocr is None
            assert app.control_bar.btn_ocr is None
            app.update_settings({"hotkey": "ctrl+shift+x", "recent_hotkey": "alt+f3"})
            assert "Ctrl+Shift+X" in str(app.control_bar.btn_capture.cget("text"))
            assert "Alt+F3" in str(app.control_bar.btn_recent.cget("text"))
            assert "OCR" not in str(app.control_bar.lbl_badge.cget("text"))

        for eff in get_effect_list():
            res = apply_named_effect(sample, eff.key)
            assert res.size == (140, 100)
        mos = numpy_block_mosaic(sample, (10, 10, 80, 60), block_size=10)
        assert mos.size == (140, 100)

        assert fmt_geom(100, 50, -300, -15) == "100x50+-300+-15"
        assert fmt_pos(-120, -40) == "+-120+-40"

        fw = app.spawn_floating_image(sample, 200, -15, capture_mode="영역 캡처")
        fw.update_idletasks()
        assert fw.winfo_y() == -15, f"Negative-Y teleport regression: y={fw.winfo_y()}"
        fw2 = app.spawn_floating_image(sample, 200, 60, capture_mode="창 캡처")
        assert len(app.floating_windows) == 2
        assert fw.pin_bar is not None and fw.pin_bar.winfo_exists()
        assert fw2.pin_bar is not None and fw2.pin_bar.winfo_exists()
        pin_texts = [
            str(w.cget("text"))
            for child in fw.pin_bar.winfo_children()
            for w in child.winfo_children()
            if isinstance(w, tk.Button)
        ]
        if is_ocr_available():
            assert "OCR" in pin_texts
        else:
            assert "OCR" not in pin_texts

        qb = QuickBarWindow(fw)
        qb.show_at_top_center(100, 100)
        assert qb.winfo_exists()
        qb.destroy()

        pre_bytes = fw.merged_pil().tobytes()
        fw.start_editing()
        fw.apply_inline_effect("contour")
        assert fw.merged_pil().tobytes() != pre_bytes
        assert fw.edit_bar is not None
        fw.edit_bar.cancel_changes()
        assert fw.merged_pil().tobytes() == pre_bytes, "Filter was not reverted on cancel!"
        assert fw.applied_effect_label == "원본"

        fw.apply_inline_effect("emboss")
        assert fw.merged_pil().tobytes() != pre_bytes
        fw.restore_original_image()
        assert fw.merged_pil().tobytes() == pre_bytes
        assert fw.applied_effect_label == "원본"

        fw.start_editing(EditBarWindow.MODE_MOSAIC)
        assert fw.draw_mode == EditBarWindow.MODE_MOSAIC
        assert not bool(fw.pin_bar.winfo_viewable())
        fw._preview_rect = (10, 10, 60, 60)
        fw._is_holding = True
        fw._active_button = 1
        fw._on_release(type("_Ev", (), {"x": 60, "y": 60, "x_root": 60, "y_root": 60})(), 1)
        assert fw.applied_effect_label == "numpy_mosaic"
        fw._paint_pen_segment((10, 10), (30, 30), erase=False)
        fw._paint_pen_segment((15, 15), (25, 25), erase=True)
        fw.apply_inline_effect("contour")
        fw.undo()
        fw.redo()
        assert fw.edit_bar is not None
        fw.edit_bar.accept_changes()
        assert len(app.session_gallery) >= 1
        fw.close_window()
        fw2.close_window()

        app.add_to_session_gallery(sample, mode="모니터 캡처")
        assert "임시 갤러리" in str(app.control_bar.btn_gallery.cget("text"))
        gw = app.show_session_gallery()
        assert gw.winfo_exists()
        first_id = int(app.session_gallery[0]["id"])
        app.remove_gallery_item(first_id)
        app.clear_session_gallery()
        assert len(app.session_gallery) == 0
        gw.destroy()

        app.record_to_db("영역 캡처", "플로팅 핀", sample, "원본", "")
        aw = AnalyticsWindow(root, app.history_db, target_pil=sample)
        assert len(aw.tree.get_children()) == 1
        aw.destroy()

        studio = open_studio_toplevel(root, initial_pil=sample)
        studio.apply_filter("emboss")
        studio.root.destroy()

        root.update_idletasks()
        root.destroy()

        if marker_path:
            with open(marker_path, "w", encoding="utf-8") as fp:
                fp.write("BUBBLIN_TK_SELF_TEST_OK\n")
        print("BUBBLIN_TK_SELF_TEST_OK")
        return 0
    finally:
        globals()["APP_DATA_DIR"] = prev_data_dir
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> None:
    if "--self-test" in sys.argv:
        marker = None
        if "--self-test-out" in sys.argv:
            idx = sys.argv.index("--self-test-out")
            if idx + 1 < len(sys.argv):
                marker = sys.argv[idx + 1]
        sys.exit(run_self_test(marker))

    root = tk.Tk()
    ScreenshotApp(root, headless_test=False)
    root.mainloop()


if __name__ == "__main__":
    main()
