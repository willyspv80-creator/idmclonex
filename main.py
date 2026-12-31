import os
import time
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
import requests
import customtkinter as ctk
from tkinter import filedialog, messagebox

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


class DownloadTask:
    def __init__(self, url, save_dir, num_threads, on_update):
        self.url = url
        self.save_dir = save_dir
        self.num_threads = num_threads
        self.on_update = on_update

        parsed = urllib.parse.urlparse(url)
        filename = os.path.basename(parsed.path)
        self.filename = urllib.parse.unquote(filename) if filename else f"download_{int(time.time())}.bin"
        self.filepath = os.path.join(save_dir, self.filename)

        self.total_size = 0
        self.downloaded = 0
        self.status = "Menyiapkan..."
        self.speed = 0.0
        self.supports_range = False

        self.paused = threading.Event()
        self.paused.set()
        self.cancelled = False
        self.lock = threading.Lock()

    def format_size(self, size_bytes):
        if size_bytes <= 0:
            return "0 B"
        units = ["B", "KB", "MB", "GB", "TB"]
        i = 0
        while size_bytes >= 1024 and i < len(units) - 1:
            size_bytes /= 1024.0
            i += 1
        return f"{size_bytes:.2f} {units[i]}"

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            head = requests.head(self.url, allow_redirects=True, timeout=15)
            self.total_size = int(head.headers.get("Content-Length", 0))
            self.supports_range = head.headers.get("Accept-Ranges", "").lower() == "bytes"
        except Exception:
            self.total_size = 0
            self.supports_range = False

        if self.total_size > 0:
            with open(self.filepath, "wb") as f:
                f.truncate(self.total_size)

        self.status = "Mengunduh"
        self.on_update(self)

        threading.Thread(target=self._speed_monitor, daemon=True).start()

        try:
            if self.supports_range and self.total_size > 1024 * 512 and self.num_threads > 1:
                self._multi_thread_download()
            else:
                self._single_thread_download()

            if self.cancelled:
                self.status = "Dibatalkan"
                if os.path.exists(self.filepath):
                    os.remove(self.filepath)
            else:
                self.status = "Selesai"
                self.speed = 0
        except Exception as e:
            self.status = f"Gagal: {str(e)[:25]}"
            self.speed = 0

        self.on_update(self)

    def _speed_monitor(self):
        last_bytes = 0
        while self.status in ["Mengunduh", "Dijeda"] and not self.cancelled:
            time.sleep(1)
            if self.status == "Dijeda":
                self.speed = 0
                last_bytes = self.downloaded
            else:
                current = self.downloaded
                self.speed = current - last_bytes
                last_bytes = current
            self.on_update(self)

    def _download_chunk(self, start, end):
        headers = {"Range": f"bytes={start}-{end}"}
        with requests.get(self.url, headers=headers, stream=True, timeout=20) as r:
            r.raise_for_status()
            with open(self.filepath, "r+b") as f:
                f.seek(start)
                for chunk in r.iter_content(chunk_size=16384):
                    if self.cancelled:
                        return
                    self.paused.wait()
                    if chunk:
                        f.write(chunk)
                        with self.lock:
                            self.downloaded += len(chunk)

    def _multi_thread_download(self):
        part_size = self.total_size // self.num_threads
        ranges = []
        for i in range(self.num_threads):
            start = i * part_size
            end = self.total_size - 1 if i == self.num_threads - 1 else (start + part_size - 1)
            ranges.append((start, end))

        with ThreadPoolExecutor(max_workers=self.num_threads) as executor:
            futures = [executor.submit(self._download_chunk, s, e) for s, e in ranges]
            for f in futures:
                f.result()

    def _single_thread_download(self):
        with requests.get(self.url, stream=True, timeout=20) as r:
            r.raise_for_status()
            if self.total_size == 0:
                self.total_size = int(r.headers.get("Content-Length", 0))
            with open(self.filepath, "wb") as f:
                for chunk in r.iter_content(chunk_size=16384):
                    if self.cancelled:
                        return
                    self.paused.wait()
                    if chunk:
                        f.write(chunk)
                        with self.lock:
                            self.downloaded += len(chunk)

    def toggle_pause(self):
        if self.status == "Mengunduh":
            self.paused.clear()
            self.status = "Dijeda"
        elif self.status == "Dijeda":
            self.paused.set()
            self.status = "Mengunduh"
        self.on_update(self)

    def cancel(self):
        self.cancelled = True
        self.paused.set()


class IDMCloneApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("CloudIDM - Internet Download Manager Clone")
        self.geometry("860x520")
        self.minsize(750, 450)

        self.save_folder = os.path.join(os.path.expanduser("~"), "Downloads")
        self.task_widgets = {}

        self._build_ui()

    def _build_ui(self):
        toolbar = ctk.CTkFrame(self, height=60, corner_radius=0)
        toolbar.pack(fill="x", padx=0, pady=0)

        btn_add = ctk.CTkButton(toolbar, text="+ Add URL", width=120, height=36, font=("Segoe UI", 13, "bold"), command=self.open_add_dialog)
        btn_add.pack(side="left", padx=(15, 8), pady=12)

        btn_folder = ctk.CTkButton(toolbar, text="Folder Simpan", width=120, height=36, fg_color="#4B5563", hover_color="#374151", command=self.choose_folder)
        btn_folder.pack(side="left", padx=5, pady=12)

        self.lbl_folder = ctk.CTkLabel(toolbar, text=f"Simpan ke: {self.save_folder}", font=("Segoe UI", 12), text_color="gray")
        self.lbl_folder.pack(side="left", padx=12)

        header = ctk.CTkFrame(self, height=34, fg_color=("gray85", "gray20"), corner_radius=6)
        header.pack(fill="x", padx=15, pady=(12, 4))

        ctk.CTkLabel(header, text="Nama File", width=230, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left", padx=10)
        ctk.CTkLabel(header, text="Ukuran", width=90, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left", padx=5)
        ctk.CTkLabel(header, text="Progress", width=180, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left", padx=5)
        ctk.CTkLabel(header, text="Kecepatan", width=100, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left", padx=5)
        ctk.CTkLabel(header, text="Aksi", width=140, anchor="center", font=("Segoe UI", 12, "bold")).pack(side="right", padx=10)

        self.scroll_frame = ctk.CTkScrollableFrame(self, corner_radius=8)
        self.scroll_frame.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    def choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.save_folder)
        if folder:
            self.save_folder = folder
            self.lbl_folder.configure(text=f"Simpan ke: {self.save_folder}")

    def open_add_dialog(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Tambah Unduhan Baru")
        dialog.geometry("480x230")
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="Masukkan URL / Tautan File:", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=20, pady=(18, 5))
        url_entry = ctk.CTkEntry(dialog, placeholder_text="https://example.com", width=440, height=36)
        url_entry.pack(padx=20, pady=5)

        try:
            clip = self.clipboard_get().strip()
            if clip.startswith("http://") or clip.startswith("https://"):
                url_entry.insert(0, clip)
        except Exception:
            pass

        thread_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        thread_frame.pack(fill="x", padx=20, pady=10)
        ctk.CTkLabel(thread_frame, text="Jumlah Koneksi (Multi-Thread):", font=("Segoe UI", 12)).pack(side="left")
        thread_opt = ctk.CTkOptionMenu(thread_frame, values=["1", "2", "4", "8"], width=80)
        thread_opt.set("4")
        thread_opt.pack(side="left", padx=10)

        def start_download():
            url = url_entry.get().strip()
            if not url.startswith("http"):
                messagebox.showerror("URL Tidak Valid", "Masukkan tautan yang diawali http:// atau https://")
                return
            threads = int(thread_opt.get())
            dialog.destroy()
            self.add_download(url, threads)

        ctk.CTkButton(dialog, text="Mulai Unduh", width=150, height=36, font=("Segoe UI", 13, "bold"), command=start_download).pack(pady=10)

    def add_download(self, url, num_threads):
        task = DownloadTask(url, self.save_folder, num_threads, self.schedule_ui_update)

        row = ctk.CTkFrame(self.scroll_frame, height=48, corner_radius=6)
        row.pack(fill="x", pady=4, padx=2)

        lbl_name = ctk.CTkLabel(row, text=task.filename[:32], width=230, anchor="w", font=("Segoe UI", 12))
        lbl_name.pack(side="left", padx=10)

        lbl_size = ctk.CTkLabel(row, text="Menghitung...", width=90, anchor="w", font=("Segoe UI", 11))
        lbl_size.pack(side="left", padx=5)

        prog_frame = ctk.CTkFrame(row, fg_color="transparent", width=180)
        prog_frame.pack(side="left", padx=5)
        progress_bar = ctk.CTkProgressBar(prog_frame, width=130, height=10)
        progress_bar.set(0)
        progress_bar.pack(side="left", pady=12)
lbl_pct = ctk.CTkLabel(prog_frame, text="0%", width=42, font=("Segoe UI", 11))
lbl_pct.pack(side="left", padx=(5, 0))
lbl_speed = ctk.CTkLabel(row, text="0 KB/s", width=100, anchor="w", font=("Segoe UI", 11))
lbl_speed.pack(side="left", padx=5)
action_frame = ctk.CTkFrame(row, fg_color="transparent")
action_frame.pack(side="right", padx=8)
btn_pause = ctk.CTkButton(action_frame, text="Pause", width=62, height=28, font=("Segoe UI", 11), command=task.toggle_pause)
btn_pause.pack(side="left", padx=3)
btn_cancel = ctk.CTkButton(action_frame, text="Batal", width=58, height=28, fg_color="#DC2626", hover_color="#B91C1C", font=("Segoe UI", 11), command=task.cancel)
btn_cancel.pack(side="left", padx=3)
self.task_widgets[task] = {
"lbl_size": lbl_size,
"progress_bar": progress_bar,
"lbl_pct": lbl_pct,
"lbl_speed": lbl_speed,
"btn_pause": btn_pause,
"btn_cancel": btn_cancel,
}
task.start()
def schedule_ui_update(self, task):
self.after(0, lambda: self._update_row(task))
def _update_row(self, task):
w = self.task_widgets.get(task)
if not w:
return
size_str = task.format_size(task.total_size) if task.total_size > 0 else task.format_size(task.downloaded)
w["lbl_size"].configure(text=size_str)
if task.total_size > 0:
pct = min(task.downloaded / task.total_size, 1.0)
w["progress_bar"].set(pct)
w["lbl_pct"].configure(text=f"{int(pct * 100)}%")
else:
w["lbl_pct"].configure(text="...")
if task.status == "Mengunduh":
w["lbl_speed"].configure(text=f"{task.format_size(task.speed)}/s")
w["btn_pause"].configure(text="Pause", state="normal")
elif task.status == "Dijeda":
w["lbl_speed"].configure(text="Dijeda")
w["btn_pause"].configure(text="Resume", state="normal")
else:
w["lbl_speed"].configure(text=task.status)
w["btn_pause"].configure(state="disabled")
w["btn_cancel"].configure(state="disabled")
if name == "main":
app = IDMCloneApp()
app.mainloop()
