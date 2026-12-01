from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox
from typing import Optional

from PIL import Image, ImageDraw, ImageTk

from bubblin_course_modules import (
    analyze_rgb_array,
    apply_named_effect,
    get_effect_list,
    get_resource_dir,
    numpy_block_mosaic,
)


class BubblinTkStudio:

    MAX_CANVAS_W = 920
    MAX_CANVAS_H = 560

    def __init__(
        self,
        root: tk.Misc,
        initial_path: Optional[str] = None,
        initial_pil: Optional[Image.Image] = None,
    ) -> None:
        self.root = root
        self.root.title("Bubblin' Capture 미니 스튜디오")
        self.root.configure(bg="#F1F5F9")

        res_dir = get_resource_dir()
        ico_path = os.path.join(res_dir, "BubblinCapture.ico")
        png_path = os.path.join(res_dir, "new icon.png")
        if os.path.isfile(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass
        for icon_cand in (png_path, ico_path):
            if os.path.isfile(icon_cand):
                try:
                    icon_img = Image.open(icon_cand).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                    self._win_icon_photo = ImageTk.PhotoImage(icon_img, master=self.root)
                    self.root.iconphoto(False, self._win_icon_photo)
                    break
                except Exception:
                    pass

        self.orig_image: Optional[Image.Image] = None
        self.work_image: Optional[Image.Image] = None
        self.tk_image: Optional[ImageTk.PhotoImage] = None
        self.display_scale: float = 1.0
        self.offset_x: int = 0
        self.offset_y: int = 0

        self.pen_color: str = "#EF4444"
        self.draw_tool: str = "pen"
        self.old_x: Optional[int] = None
        self.old_y: Optional[int] = None
        self.mosaic_start: Optional[tuple] = None

        self._build_menu()
        self._build_toolbar()
        self._build_canvas()
        self._build_statusbar()

        if initial_pil is not None:
            self.load_pil_image(initial_pil)
        elif initial_path and os.path.isfile(initial_path):
            self.load_image_file(initial_path)
        else:
            self._create_blank_canvas()

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        filemenu = tk.Menu(menubar, tearoff=0)
        filemenu.add_command(label="열기 (Open)", command=self.open_dialog)
        filemenu.add_command(label="저장 (Save As)", command=self.save_dialog)
        filemenu.add_separator()
        filemenu.add_command(label="닫기", command=self.root.destroy)
        menubar.add_cascade(label="파일", menu=filemenu)

        ipmenu = tk.Menu(menubar, tearoff=0)
        ipmenu.add_command(label="원본 복원", command=self.restore_original)
        ipmenu.add_separator()
        for eff in get_effect_list():
            ipmenu.add_command(
                label=eff.label,
                command=lambda k=eff.key: self.apply_filter(k),
            )
        menubar.add_cascade(label="영상처리", menu=ipmenu)

        drawmenu = tk.Menu(menubar, tearoff=0)
        drawmenu.add_command(label="펜 색상 변경", command=self.choose_color)
        drawmenu.add_command(label="펜 모드", command=lambda: self.set_tool("pen"))
        drawmenu.add_command(label="모자이크 모드(NumPy)", command=lambda: self.set_tool("mosaic"))
        menubar.add_cascade(label="그리기", menu=drawmenu)

        self.root.config(menu=menubar)

    def _build_toolbar(self) -> None:
        bar = tk.Frame(self.root, bg="#FFFFFF", bd=1, relief=tk.RAISED, padx=8, pady=6)
        bar.pack(fill=tk.X, padx=8, pady=(8, 4))

        tk.Button(bar, text="열기", command=self.open_dialog, width=6).pack(side=tk.LEFT, padx=2)
        tk.Button(
            bar, text="저장", command=self.save_dialog, width=6, bg="#0284C7", fg="white"
        ).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="원본복원", command=self.restore_original, width=8).pack(
            side=tk.LEFT, padx=(6, 4)
        )

        for eff in get_effect_list():
            short_name = eff.label.split("(")[0]
            tk.Button(
                bar,
                text=short_name,
                command=lambda k=eff.key: self.apply_filter(k),
                bg="#F8FAFC",
            ).pack(side=tk.LEFT, padx=2)

        self.btn_tool = tk.Button(
            bar, text="도구: 펜", command=self.toggle_tool, bg="#E0F2FE", width=12
        )
        self.btn_tool.pack(side=tk.LEFT, padx=(8, 2))

        self.btn_color = tk.Button(
            bar, text="색상", command=self.choose_color, bg=self.pen_color, fg="white", width=5
        )
        self.btn_color.pack(side=tk.LEFT, padx=2)

        tk.Label(bar, text="굵기:", bg="#FFFFFF").pack(side=tk.LEFT, padx=(6, 0))
        self.size_scale = tk.Scale(
            bar,
            from_=2,
            to=36,
            orient=tk.HORIZONTAL,
            length=100,
            bg="#FFFFFF",
            highlightthickness=0,
        )
        self.size_scale.set(6)
        self.size_scale.pack(side=tk.LEFT, padx=2)

    def _build_canvas(self) -> None:
        self.canvas = tk.Canvas(
            self.root,
            width=self.MAX_CANVAS_W,
            height=self.MAX_CANVAS_H,
            bg="#1E293B",
            highlightthickness=1,
            highlightbackground="#94A3B8",
        )
        self.canvas.pack(padx=8, pady=4)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)

    def _build_statusbar(self) -> None:
        self.status_var = tk.StringVar(value="준비 완료")
        status = tk.Label(
            self.root,
            textvariable=self.status_var,
            anchor=tk.W,
            bg="#E2E8F0",
            fg="#0F172A",
            padx=10,
            pady=4,
            font=("맑은 고딕", 9),
        )
        status.pack(fill=tk.X, side=tk.BOTTOM)

    def _create_blank_canvas(self) -> None:
        blank = Image.new("RGB", (800, 480), color=(255, 255, 255))
        self.load_pil_image(blank)

    def load_pil_image(self, pil_img: Image.Image) -> None:
        rgb = pil_img.convert("RGB")
        self.orig_image = rgb.copy()
        self.work_image = rgb.copy()
        self._refresh_canvas()

    def load_image_file(self, path: str) -> None:
        try:
            with Image.open(path) as img:
                self.load_pil_image(img)
        except Exception as exc:
            messagebox.showerror("열기 오류", f"이미지를 열 수 없습니다:\n{exc}", parent=self.root)

    def open_dialog(self) -> None:
        fname = filedialog.askopenfilename(
            parent=self.root,
            title="이미지 열기",
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.bmp"), ("All Files", "*.*")],
        )
        if fname:
            self.load_image_file(fname)

    def save_dialog(self) -> None:
        if self.work_image is None:
            return
        fname = filedialog.asksaveasfilename(
            parent=self.root,
            title="편집 이미지 저장",
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg"), ("BMP", "*.bmp")],
        )
        if not fname:
            return
        try:
            self.work_image.save(fname)
            messagebox.showinfo("저장 완료", f"이미지가 저장되었습니다:\n{fname}", parent=self.root)
        except Exception as exc:
            messagebox.showerror("저장 오류", str(exc), parent=self.root)

    def restore_original(self) -> None:
        if self.orig_image is None:
            return
        self.work_image = self.orig_image.copy()
        self._refresh_canvas()

    def apply_filter(self, effect_key: str) -> None:
        if self.work_image is None:
            return
        self.work_image = apply_named_effect(self.work_image, effect_key)
        self._refresh_canvas()

    def set_tool(self, tool_name: str) -> None:
        self.draw_tool = tool_name
        label = "도구: 펜" if tool_name == "pen" else "도구: 모자이크"
        self.btn_tool.config(text=label)

    def toggle_tool(self) -> None:
        self.set_tool("mosaic" if self.draw_tool == "pen" else "pen")

    def choose_color(self) -> None:
        _, hex_color = colorchooser.askcolor(
            color=self.pen_color, title="펜 색상 선택", parent=self.root
        )
        if hex_color:
            self.pen_color = hex_color
            self.btn_color.config(bg=hex_color)

    def _canvas_to_image(self, cx: int, cy: int) -> tuple:
        ix = int(round((cx - self.offset_x) / self.display_scale))
        iy = int(round((cy - self.offset_y) / self.display_scale))
        return ix, iy

    def _refresh_canvas(self) -> None:
        if self.work_image is None:
            return
        iw, ih = self.work_image.size
        scale_w = self.MAX_CANVAS_W / max(1, iw)
        scale_h = self.MAX_CANVAS_H / max(1, ih)
        self.display_scale = min(1.0, scale_w, scale_h)
        dw = max(1, int(round(iw * self.display_scale)))
        dh = max(1, int(round(ih * self.display_scale)))
        self.offset_x = (self.MAX_CANVAS_W - dw) // 2
        self.offset_y = (self.MAX_CANVAS_H - dh) // 2

        preview = (
            self.work_image
            if self.display_scale == 1.0
            else self.work_image.resize((dw, dh), Image.Resampling.LANCZOS)
        )
        self.tk_image = ImageTk.PhotoImage(preview, master=self.root)
        self.canvas.delete("all")
        self.canvas.create_image(
            self.offset_x, self.offset_y, anchor=tk.NW, image=self.tk_image
        )

        stats = analyze_rgb_array(self.work_image)
        self.status_var.set(
            f"해상도: {stats['width']} x {stats['height']} px   |   "
            f"NumPy 평균 RGB: ({stats['mean_r']}, {stats['mean_g']}, {stats['mean_b']})   |   "
            f"평균 휘도(Luma): {stats['luma_mean']} (표준편차 {stats['luma_std']})"
        )

    def on_press(self, event: tk.Event) -> None:
        if self.work_image is None:
            return
        self.old_x, self.old_y = event.x, event.y
        if self.draw_tool == "mosaic":
            self.mosaic_start = (event.x, event.y)

    def on_drag(self, event: tk.Event) -> None:
        if self.work_image is None:
            return
        if self.draw_tool == "pen" and self.old_x is not None and self.old_y is not None:
            brush_w = max(1, int(self.size_scale.get()))
            self.canvas.create_line(
                self.old_x,
                self.old_y,
                event.x,
                event.y,
                capstyle=tk.ROUND,
                width=max(1, int(round(brush_w * self.display_scale))),
                fill=self.pen_color,
            )
            p1 = self._canvas_to_image(self.old_x, self.old_y)
            p2 = self._canvas_to_image(event.x, event.y)
            draw = ImageDraw.Draw(self.work_image)
            draw.line([p1, p2], fill=self.pen_color, width=brush_w)
            self.old_x, self.old_y = event.x, event.y
        elif self.draw_tool == "mosaic" and self.mosaic_start is not None:
            self.canvas.delete("mosaic_preview")
            self.canvas.create_rectangle(
                self.mosaic_start[0],
                self.mosaic_start[1],
                event.x,
                event.y,
                outline="#38BDF8",
                dash=(4, 3),
                width=2,
                tags="mosaic_preview",
            )

    def on_release(self, event: tk.Event) -> None:
        if self.work_image is None:
            return
        if self.draw_tool == "mosaic" and self.mosaic_start is not None:
            self.canvas.delete("mosaic_preview")
            x1, y1 = self._canvas_to_image(self.mosaic_start[0], self.mosaic_start[1])
            x2, y2 = self._canvas_to_image(event.x, event.y)
            block_size = max(4, int(self.size_scale.get()) // 2 + 4)
            self.work_image = numpy_block_mosaic(
                self.work_image, (x1, y1, x2, y2), block_size=block_size
            )
            self.mosaic_start = None
        self.old_x = None
        self.old_y = None
        self._refresh_canvas()


def open_studio_toplevel(
    master: tk.Misc, initial_pil: Optional[Image.Image] = None
) -> BubblinTkStudio:
    top = tk.Toplevel(master)
    studio = BubblinTkStudio(top, initial_pil=initial_pil)
    top._studio_ref = studio
    top.lift()
    top.focus_force()
    return studio


def main() -> None:
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    root = tk.Tk()
    BubblinTkStudio(root, initial_path=initial)
    root.mainloop()


if __name__ == "__main__":
    main()
