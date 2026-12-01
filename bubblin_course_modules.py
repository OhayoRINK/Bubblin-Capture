from __future__ import annotations

import csv
from datetime import datetime
import os
import re
import sqlite3
import sys
from typing import Dict, List, Optional, Tuple

import matplotlib
from matplotlib import font_manager
from matplotlib.figure import Figure
import numpy as np
import pandas as pd
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def get_resource_dir() -> str:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass and os.path.isdir(meipass):
        return str(meipass)
    return os.path.dirname(os.path.abspath(__file__))


def get_app_data_dir() -> str:
    import tempfile

    base_dir = os.environ.get("APPDATA") or os.path.expanduser("~")
    app_dir = os.path.join(base_dir, "BubblinCapture")
    try:
        os.makedirs(app_dir, exist_ok=True)
        return app_dir
    except OSError:
        fallback_dir = os.path.join(tempfile.gettempdir(), "BubblinCapture")
        os.makedirs(fallback_dir, exist_ok=True)
        return fallback_dir


def configure_matplotlib_fonts() -> None:
    matplotlib.rcParams["font.family"] = ["Malgun Gothic", "sans-serif"]
    matplotlib.rcParams["axes.unicode_minus"] = False


configure_matplotlib_fonts()


_HOTKEY_TOKEN_RE = re.compile(
    r"^(?:(?:ctrl|alt|shift|win)\+)*(?:[a-z0-9\-=\[\];',./\\`]|f(?:[1-9]|1[0-2])|space|tab|esc|enter|backspace|print_screen|prtsc|insert|delete|home|end|page_up|page_down|up|down|left|right)$"
)
_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\s]+')

_HOTKEY_DISPLAY_MAP = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "space": "Space",
    "tab": "Tab",
    "esc": "ESC",
    "enter": "Enter",
    "backspace": "Backspace",
    "print_screen": "PrtSc",
    "prtsc": "PrtSc",
    "insert": "Ins",
    "delete": "Del",
    "home": "Home",
    "end": "End",
    "page_up": "PgUp",
    "page_down": "PgDn",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
}


def validate_hotkey_expr(expr: str) -> bool:
    normalized = (expr or "").strip().lower().replace(" ", "")
    if not normalized:
        return False
    return bool(_HOTKEY_TOKEN_RE.match(normalized))


def format_hotkey_display(expr: str) -> str:
    normalized = (expr or "").strip().lower().replace(" ", "")
    if not normalized:
        return "-"
    parts = [p for p in normalized.split("+") if p]
    formatted: List[str] = []
    for part in parts:
        if part in _HOTKEY_DISPLAY_MAP:
            formatted.append(_HOTKEY_DISPLAY_MAP[part])
        elif len(part) == 1 and part.isalpha():
            formatted.append(part.upper())
        elif part.startswith("f") and part[1:].isdigit():
            formatted.append(part.upper())
        else:
            formatted.append(part)
    return "+".join(formatted)


def sanitize_prefix(prefix: str, default: str = "screenshot") -> str:
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", (prefix or "").strip())
    cleaned = cleaned.strip("_.")
    return cleaned or default


class ImageEffectBase:

    def __init__(self, key: str, label: str) -> None:
        self.key = key
        self.label = label

    def _split_rgb_alpha(self, img: Image.Image) -> Tuple[Image.Image, Optional[Image.Image]]:
        if img.mode == "RGBA":
            return img.convert("RGB"), img.getchannel("A")
        return img.convert("RGB"), None

    def _merge_alpha(
        self, rgb_img: Image.Image, alpha: Optional[Image.Image]
    ) -> Image.Image:
        if alpha is not None:
            out = rgb_img.convert("RGBA")
            out.putalpha(alpha)
            return out
        return rgb_img

    def apply(self, img: Image.Image) -> Image.Image:
        raise NotImplementedError("하위 필터 클래스에서 apply()를 구현해야 합니다.")


class ContourEffect(ImageEffectBase):

    def __init__(self) -> None:
        super().__init__("contour", "외곽선(Contour)")

    def apply(self, img: Image.Image) -> Image.Image:
        rgb, alpha = self._split_rgb_alpha(img)
        return self._merge_alpha(rgb.filter(ImageFilter.CONTOUR), alpha)


class EmbossEffect(ImageEffectBase):

    def __init__(self) -> None:
        super().__init__("emboss", "엠보스(Emboss)")

    def apply(self, img: Image.Image) -> Image.Image:
        rgb, alpha = self._split_rgb_alpha(img)
        return self._merge_alpha(rgb.filter(ImageFilter.EMBOSS), alpha)


class BlurEffect(ImageEffectBase):

    def __init__(self, radius: float = 2.5) -> None:
        super().__init__("blur", "블러(Blur)")
        self.radius = radius

    def apply(self, img: Image.Image) -> Image.Image:
        rgb, alpha = self._split_rgb_alpha(img)
        return self._merge_alpha(
            rgb.filter(ImageFilter.GaussianBlur(radius=self.radius)), alpha
        )


class SharpenEffect(ImageEffectBase):

    def __init__(self) -> None:
        super().__init__("sharpen", "선명화(Sharpen)")

    def apply(self, img: Image.Image) -> Image.Image:
        rgb, alpha = self._split_rgb_alpha(img)
        return self._merge_alpha(rgb.filter(ImageFilter.SHARPEN), alpha)


class GrayscaleContrastEffect(ImageEffectBase):

    def __init__(self, factor: float = 1.35) -> None:
        super().__init__("gray_contrast", "고대비 흑백")
        self.factor = factor

    def apply(self, img: Image.Image) -> Image.Image:
        rgb, alpha = self._split_rgb_alpha(img)
        gray = rgb.convert("L").convert("RGB")
        enhanced = ImageEnhance.Contrast(gray).enhance(self.factor)
        return self._merge_alpha(enhanced, alpha)


EFFECT_REGISTRY: Dict[str, ImageEffectBase] = {
    effect.key: effect
    for effect in (
        ContourEffect(),
        EmbossEffect(),
        BlurEffect(),
        SharpenEffect(),
        GrayscaleContrastEffect(),
    )
}


def get_effect_list() -> List[ImageEffectBase]:
    return list(EFFECT_REGISTRY.values())


def apply_named_effect(img: Image.Image, effect_key: str) -> Image.Image:
    effect = EFFECT_REGISTRY.get(effect_key)
    if effect is None:
        raise ValueError(f"알 수 없는 필터 키입니다: {effect_key}")
    return effect.apply(img)


def numpy_block_mosaic(
    img: Image.Image, box: Tuple[int, int, int, int], block_size: int = 10
) -> Image.Image:
    arr = np.array(img.convert("RGBA"), copy=True)
    h, w, _ = arr.shape
    x1, y1, x2, y2 = box
    x1 = max(0, min(w, int(min(x1, x2))))
    x2 = max(0, min(w, int(max(x1, x2))))
    y1 = max(0, min(h, int(min(y1, y2))))
    y2 = max(0, min(h, int(max(y1, y2))))
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return img.copy()

    step = max(2, int(block_size))
    roi = arr[y1:y2, x1:x2]
    rh, rw, _ = roi.shape
    for by in range(0, rh, step):
        by_end = min(rh, by + step)
        for bx in range(0, rw, step):
            bx_end = min(rw, bx + step)
            block_mean = roi[by:by_end, bx:bx_end].mean(axis=(0, 1))
            roi[by:by_end, bx:bx_end] = block_mean.astype(np.uint8)

    out = Image.fromarray(arr, mode="RGBA")
    return out if img.mode == "RGBA" else out.convert(img.mode)


def analyze_rgb_array(img: Image.Image) -> Dict[str, object]:
    rgb_arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    if rgb_arr.size == 0:
        bins = np.linspace(0, 256, 65)
        zeros = np.zeros(64, dtype=np.int64)
        return {
            "width": 0,
            "height": 0,
            "mean_r": 0.0,
            "mean_g": 0.0,
            "mean_b": 0.0,
            "luma_mean": 0.0,
            "luma_std": 0.0,
            "bins": bins,
            "hist_r": zeros,
            "hist_g": zeros,
            "hist_b": zeros,
        }

    mean_r = float(rgb_arr[:, :, 0].mean())
    mean_g = float(rgb_arr[:, :, 1].mean())
    mean_b = float(rgb_arr[:, :, 2].mean())
    luma = (
        0.299 * rgb_arr[:, :, 0]
        + 0.587 * rgb_arr[:, :, 1]
        + 0.114 * rgb_arr[:, :, 2]
    )

    bins = np.linspace(0, 256, 65)
    hist_r, _ = np.histogram(rgb_arr[:, :, 0], bins=bins)
    hist_g, _ = np.histogram(rgb_arr[:, :, 1], bins=bins)
    hist_b, _ = np.histogram(rgb_arr[:, :, 2], bins=bins)

    return {
        "width": int(rgb_arr.shape[1]),
        "height": int(rgb_arr.shape[0]),
        "mean_r": round(mean_r, 1),
        "mean_g": round(mean_g, 1),
        "mean_b": round(mean_b, 1),
        "luma_mean": round(float(luma.mean()), 1),
        "luma_std": round(float(luma.std()), 1),
        "bins": bins,
        "hist_r": hist_r,
        "hist_g": hist_g,
        "hist_b": hist_b,
    }


class CaptureHistoryDB:

    CREATE_SQL = """
    CREATE TABLE IF NOT EXISTS captures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        mode TEXT NOT NULL,
        action TEXT NOT NULL,
        width INTEGER NOT NULL,
        height INTEGER NOT NULL,
        mean_r REAL NOT NULL,
        mean_g REAL NOT NULL,
        mean_b REAL NOT NULL,
        effect TEXT NOT NULL,
        saved_path TEXT NOT NULL
    )
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = os.path.abspath(db_path)
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_schema(self) -> None:
        con = self._connect()
        try:
            con.execute(self.CREATE_SQL)
            con.commit()
        finally:
            con.close()

    def record_capture(
        self,
        mode: str,
        action: str,
        pil_img: Image.Image,
        effect: str = "원본",
        saved_path: str = "",
        created_at: Optional[str] = None,
    ) -> int:
        stats = analyze_rgb_array(pil_img)
        ts = created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        con = self._connect()
        try:
            cur = con.execute(
                """
                INSERT INTO captures
                (created_at, mode, action, width, height, mean_r, mean_g, mean_b, effect, saved_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    mode,
                    action,
                    int(stats["width"]),
                    int(stats["height"]),
                    float(stats["mean_r"]),
                    float(stats["mean_g"]),
                    float(stats["mean_b"]),
                    effect,
                    saved_path,
                ),
            )
            con.commit()
            return int(cur.lastrowid)
        finally:
            con.close()

    def get_recent_records(self, limit: int = 50) -> List[Dict[str, object]]:
        con = self._connect()
        try:
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT * FROM captures ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        finally:
            con.close()
        return [dict(row) for row in rows]

    def get_dataframe(self) -> pd.DataFrame:
        con = self._connect()
        try:
            df = pd.read_sql_query("SELECT * FROM captures ORDER BY id ASC", con)
        finally:
            con.close()
        if not df.empty:
            df["pixels"] = df["width"] * df["height"]
        else:
            df = pd.DataFrame(
                columns=[
                    "id",
                    "created_at",
                    "mode",
                    "action",
                    "width",
                    "height",
                    "mean_r",
                    "mean_g",
                    "mean_b",
                    "effect",
                    "saved_path",
                    "pixels",
                ]
            )
        return df

    def export_to_csv(self, csv_path: str) -> str:
        records = self.get_recent_records(limit=10000)
        headers = [
            "id",
            "created_at",
            "mode",
            "action",
            "width",
            "height",
            "mean_r",
            "mean_g",
            "mean_b",
            "effect",
            "saved_path",
        ]
        out_path = os.path.abspath(csv_path)
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w", newline="", encoding="utf-8-sig") as fp:
            writer = csv.writer(fp)
            writer.writerow(headers)
            for rec in reversed(records):
                writer.writerow([rec.get(h, "") for h in headers])
        return out_path

    def clear_all(self) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM captures")
            con.commit()


def build_analytics_figure(
    df: pd.DataFrame, target_img: Optional[Image.Image] = None
) -> Figure:
    fig = Figure(figsize=(10.6, 3.8), dpi=110, facecolor="#FFFFFF")
    ax1, ax2, ax3 = fig.subplots(1, 3)
    fig.subplots_adjust(left=0.05, right=0.98, top=0.84, bottom=0.18, wspace=0.28)

    ax1.set_title("캡처 모드별 사용 비율", fontsize=11, fontweight="bold", pad=10)
    if df is not None and not df.empty:
        mode_counts = df["mode"].value_counts()
        palette = ["#0284C7", "#0D9488", "#6366F1", "#F59E0B", "#EC4899"]
        _, _, autotexts = ax1.pie(
            mode_counts.values,
            labels=mode_counts.index.tolist(),
            autopct="%1.1f%%",
            startangle=140,
            colors=palette[: len(mode_counts)],
            textprops={"fontsize": 8.5, "color": "#0F172A"},
        )
        for autotext in autotexts:
            autotext.set_color("#FFFFFF")
            autotext.set_fontweight("bold")
    else:
        ax1.text(
            0.5,
            0.5,
            "캡처 이력이 없습니다.\n캡처를 실행하면 통계가 표시됩니다.",
            ha="center",
            va="center",
            fontsize=9,
            color="#64748B",
        )
        ax1.axis("off")

    ax2.set_title("모드별 평균 해상도 (KPixels)", fontsize=11, fontweight="bold", pad=10)
    ax2.set_facecolor("#F8FAFC")
    if df is not None and not df.empty:
        work_df = df.copy()
        if "pixels" not in work_df.columns:
            work_df["pixels"] = work_df["width"] * work_df["height"]
        grouped = work_df.groupby("mode", sort=False)["pixels"].mean() / 1000.0
        bars = ax2.bar(
            grouped.index.tolist(),
            grouped.values,
            color=["#0284C7", "#0D9488", "#6366F1", "#F59E0B"][: len(grouped)],
            width=0.55,
            edgecolor="#0F172A",
            linewidth=0.6,
        )
        ax2.set_ylabel("평균 픽셀 수 (천 개)", fontsize=9)
        ax2.tick_params(axis="x", labelsize=8.5, rotation=12)
        ax2.tick_params(axis="y", labelsize=8.5)
        ax2.grid(axis="y", linestyle="--", alpha=0.4)
        top_lim = max(grouped.values) * 1.22 if len(grouped) > 0 else 10
        ax2.set_ylim(0, max(1.0, top_lim))
        for bar, val in zip(bars, grouped.values):
            ax2.text(
                bar.get_x() + bar.get_width() / 2,
                val + top_lim * 0.02,
                f"{val:,.0f}K",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
                color="#0F172A",
            )
    else:
        ax2.text(
            0.5,
            0.5,
            "데이터 대기 중",
            ha="center",
            va="center",
            fontsize=9,
            color="#64748B",
            transform=ax2.transAxes,
        )

    ax3.set_title("선택 이미지 RGB 밝기 히스토그램", fontsize=11, fontweight="bold", pad=10)
    ax3.set_facecolor("#F8FAFC")
    if target_img is not None:
        rgb_stats = analyze_rgb_array(target_img)
        bins = rgb_stats["bins"]
        centers = 0.5 * (bins[:-1] + bins[1:])
        for key, color, label in (
            ("hist_r", "#EF4444", f"R ({rgb_stats['mean_r']})"),
            ("hist_g", "#10B981", f"G ({rgb_stats['mean_g']})"),
            ("hist_b", "#3B82F6", f"B ({rgb_stats['mean_b']})"),
        ):
            vals = rgb_stats[key]
            ax3.plot(centers, vals, color=color, linewidth=1.4, label=label)
            ax3.fill_between(centers, vals, color=color, alpha=0.14)
        ax3.set_xlim(0, 255)
        ax3.set_xlabel("픽셀 밝기 (0~255)", fontsize=9)
        ax3.set_ylabel("빈도", fontsize=9)
        ax3.tick_params(labelsize=8.5)
        ax3.grid(linestyle="--", alpha=0.35)
        ax3.legend(loc="upper right", fontsize=7.5, frameon=True)
    else:
        ax3.text(
            0.5,
            0.5,
            "선택된 이미지가 없습니다.\n플로팅 이미지를 우클릭해 분석하세요.",
            ha="center",
            va="center",
            fontsize=9,
            color="#64748B",
            transform=ax3.transAxes,
        )

    return fig


_OCR_ENGINE = None
_OCR_LOCK = None


def is_ocr_available() -> bool:
    if os.environ.get("BUBBLIN_DISABLE_OCR") == "1":
        return False
    import importlib.util

    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        return False
    if importlib.util.find_spec("onnxruntime") is None:
        return False
    res_dir = get_resource_dir()
    for cand in (
        os.path.join(res_dir, "ocr_models", "korean_rec.onnx"),
        os.path.join(res_dir, "assets", "ocr_models", "korean_rec.onnx"),
    ):
        if os.path.isfile(cand):
            return True
    return False


def _get_ocr_engine():
    global _OCR_ENGINE, _OCR_LOCK
    import threading

    if _OCR_LOCK is None:
        _OCR_LOCK = threading.Lock()

    with _OCR_LOCK:
        if _OCR_ENGINE is not None:
            return _OCR_ENGINE

        import importlib
        import rapidocr_onnxruntime.ch_ppocr_v2_cls
        import rapidocr_onnxruntime.ch_ppocr_v3_det
        import rapidocr_onnxruntime.ch_ppocr_v3_rec
        import rapidocr_onnxruntime.utils as _rutils
        from rapidocr_onnxruntime import RapidOCR

        if not getattr(RapidOCR.init_module, "_bubblin_patched", False):
            @staticmethod
            def _patched_init_module(module_name: str, class_name: str):
                for cand in (f"rapidocr_onnxruntime.{module_name}", module_name):
                    try:
                        mod = importlib.import_module(cand)
                        return getattr(mod, class_name)
                    except ImportError:
                        continue
                mod = importlib.import_module(module_name)
                return getattr(mod, class_name)

            _patched_init_module._bubblin_patched = True
            RapidOCR.init_module = _patched_init_module

        if not getattr(_rutils.UpdateParameters.update_rec_params, "_bubblin_patched", False):
            _orig_update_rec = _rutils.UpdateParameters.update_rec_params

            def _patched_update_rec(self, config, rec_dict):
                keys_path = rec_dict.pop("rec_keys_path", None)
                out = _orig_update_rec(self, config, rec_dict)
                if keys_path:
                    out["keys_path"] = keys_path
                return out

            _patched_update_rec._bubblin_patched = True
            _rutils.UpdateParameters.update_rec_params = _patched_update_rec

        res_dir = get_resource_dir()
        ocr_dir = os.path.join(res_dir, "ocr_models")
        if not os.path.isdir(ocr_dir):
            ocr_dir = os.path.join(res_dir, "assets", "ocr_models")
        det_path = os.path.join(ocr_dir, "ch_PP-OCRv4_det_infer.onnx")
        rec_path = os.path.join(ocr_dir, "korean_rec.onnx")
        dict_path = os.path.join(ocr_dir, "korean_dict.txt")

        kwargs = {"use_angle_cls": False}
        if os.path.isfile(det_path):
            kwargs["det_model_path"] = det_path
        if os.path.isfile(rec_path) and os.path.isfile(dict_path):
            kwargs["rec_model_path"] = rec_path
            kwargs["rec_keys_path"] = dict_path

        _OCR_ENGINE = RapidOCR(**kwargs)
        return _OCR_ENGINE


def _group_ocr_lines(results) -> str:
    items = []
    for box, txt, _score in results:
        clean_txt = str(txt).strip()
        if not clean_txt:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x_left = min(xs)
        y_mid = 0.5 * (min(ys) + max(ys))
        height = max(1.0, max(ys) - min(ys))
        items.append((y_mid, x_left, height, clean_txt))

    if not items:
        return ""

    items.sort(key=lambda it: (it[0], it[1]))
    lines = []
    for y_mid, x_left, height, clean_txt in items:
        placed = False
        for line in lines:
            avg_y = sum(p[0] for p in line) / len(line)
            avg_h = sum(p[2] for p in line) / len(line)
            if abs(y_mid - avg_y) <= max(10.0, avg_h * 0.6):
                line.append((y_mid, x_left, height, clean_txt))
                placed = True
                break
        if not placed:
            lines.append([(y_mid, x_left, height, clean_txt)])

    output_lines: List[str] = []
    for line in lines:
        line.sort(key=lambda p: p[1])
        output_lines.append(" ".join(p[3] for p in line))
    return "\n".join(output_lines).strip()


def extract_text_from_pil(img: Image.Image) -> str:
    if img is None or img.width <= 1 or img.height <= 1:
        return ""

    if img.mode == "RGBA":
        bg_white = Image.new("RGB", img.size, (255, 255, 255))
        bg_white.paste(img, mask=img.getchannel("A"))
        rgb = bg_white
    else:
        rgb = img.convert("RGB")

    if min(rgb.size) < 300:
        rgb = rgb.resize((rgb.width * 2, rgb.height * 2), Image.Resampling.LANCZOS)
    elif max(rgb.size) > 2200:
        ratio = 2200.0 / max(rgb.size)
        rgb = rgb.resize(
            (max(1, int(rgb.width * ratio)), max(1, int(rgb.height * ratio))),
            Image.Resampling.LANCZOS,
        )

    bg_pixel = tuple(int(c) for c in rgb.getpixel((0, 0)))
    padded = ImageOps.expand(rgb, border=20, fill=bg_pixel)

    engine = _get_ocr_engine()
    res, _elapse = engine(np.array(padded), unclip_ratio=1.8, text_score=0.45)
    if not res:
        return ""
    return _group_ocr_lines(res)
