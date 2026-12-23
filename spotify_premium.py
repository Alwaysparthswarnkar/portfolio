import tkinter as tk
from tkinter import ttk
import threading
import time
import os
import glob
import json
import av
import yt_dlp
import numpy as np
import sounddevice as sd
import keyboard

# --- CONFIGURATION ---
SAMPLE_RATE = 44100  # High-Fidelity 44.1 kHz CD-Quality Stereo
CACHE_DIR = "music_cache"
LIBRARY_FILE = os.path.join(CACHE_DIR, "offline_library.json")


class SpotifyFlowApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Spotify Flow (HQ Low-Data Music Player)")
        self.root.geometry("480x540")
        self.root.resizable(False, False)
        self.root.configure(bg="#121212")

        os.makedirs(CACHE_DIR, exist_ok=True)
        self.offline_library = self.load_library()

        # Hotkey & Playback State
        self.hotkey = "f9"
        self.waiting_for_hotkey = False
        self.tracks = []          # Current list of dicts: {id, title, duration, uploader}
        self.current_index = -1
        self.audio_data = None    # Shape: (N, 2) float32 stereo
        self.duration = 0.0
        self.is_playing = False
        self.is_loading = False
        self.pause_offset = 0.0
        self.play_start_time = 0.0
        self.user_dragging_seek = False
        self.volume = 0.85

        self.build_ui()
        self.show_cached_library()

        # Global Play/Pause hotkey listener
        keyboard.hook(self.on_key_event)

        # Progress bar & auto-next loop
        self.update_progress_loop()

    def load_library(self):
        if os.path.exists(LIBRARY_FILE):
            try:
                with open(LIBRARY_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save_library(self):
        try:
            with open(LIBRARY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.offline_library, f, indent=2)
        except Exception:
            pass

    def build_ui(self):
        # Top Header & Data Usage Badge
        header = tk.Frame(self.root, bg="#121212")
        header.pack(fill=tk.X, padx=15, pady=(12, 4))

        tk.Label(
            header, text="🟢 Spotify Flow",
            font=("Segoe UI", 13, "bold"), fg="#1DB954", bg="#121212"
        ).pack(side=tk.LEFT)

        self.data_badge = tk.Label(
            header, text="Data Used: 0.0 MB (Smart Cache Active)",
            font=("Segoe UI", 8, "bold"), fg="#a7f3d0", bg="#064e3b", padx=8, pady=2
        )
        self.data_badge.pack(side=tk.RIGHT)

        # Search Bar Row
        search_frame = tk.Frame(self.root, bg="#121212")
        search_frame.pack(fill=tk.X, padx=15, pady=6)

        self.search_entry = tk.Entry(
            search_frame, font=("Segoe UI", 10), bg="#282828", fg="#ffffff",
            insertbackground="white", relief="flat"
        )
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=(0, 6))
        self.search_entry.insert(0, "Search any song or artist...")
        self.search_entry.bind("<FocusIn>", lambda e: self.clear_placeholder())
        self.search_entry.bind("<Return>", lambda e: self.search_music())

        tk.Button(
            search_frame, text="🔍 Search", command=self.search_music,
            font=("Segoe UI", 9, "bold"), bg="#1DB954", fg="#000000",
            relief="flat", padx=10, pady=4
        ).pack(side=tk.LEFT, padx=(0, 4))

        tk.Button(
            search_frame, text="💾 Offline Library", command=self.show_cached_library,
            font=("Segoe UI", 8, "bold"), bg="#282828", fg="#ffffff",
            relief="flat", padx=8, pady=5
        ).pack(side=tk.RIGHT)

        # Data Saver Quality Mode Row
        mode_frame = tk.Frame(self.root, bg="#121212")
        mode_frame.pack(fill=tk.X, padx=15, pady=2)

        tk.Label(
            mode_frame, text="Audio Stream Quality:",
            font=("Segoe UI", 8), fg="#b3b3b3", bg="#121212"
        ).pack(side=tk.LEFT)

        self.quality_var = tk.StringVar(value="High Quality Opus (~128kbps • ~2.5 MB/song)")
        qualities = [
            "High Quality Opus (~128kbps • ~2.5 MB/song)",
            "Ultra Data Saver (~64kbps Opus • ~1.1 MB/song)"
        ]
        self.quality_menu = ttk.Combobox(
            mode_frame, textvariable=self.quality_var, values=qualities,
            state="readonly", font=("Segoe UI", 8)
        )
        self.quality_menu.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(8, 0))

        # Song Results Listbox
        list_frame = tk.Frame(self.root, bg="#181818")
        list_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=8)

        self.song_listbox = tk.Listbox(
            list_frame, font=("Segoe UI", 9), bg="#181818", fg="#ffffff",
            selectbackground="#1DB954", selectforeground="#000000",
            relief="flat", highlightthickness=0, activestyle="none"
        )
        self.song_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.song_listbox.bind("<Double-Button-1>", lambda e: self.play_selected_track())
        self.song_listbox.bind("<Return>", lambda e: self.play_selected_track())

        scrollbar = tk.Scrollbar(list_frame, command=self.song_listbox.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.song_listbox.config(yscrollcommand=scrollbar.set)

        # Now Playing Card
        player_card = tk.Frame(self.root, bg="#181818", padx=12, pady=10)
        player_card.pack(fill=tk.X, padx=15, pady=(0, 8))

        self.now_playing_lbl = tk.Label(
            player_card, text="Double-click any song to play",
            font=("Segoe UI", 10, "bold"), fg="#ffffff", bg="#181818", anchor="w"
        )
        self.now_playing_lbl.pack(fill=tk.X)

        self.status_lbl = tk.Label(
            player_card, text="Ad-Free • 44.1kHz Stereo • Zero-Data Replay Cache",
            font=("Segoe UI", 8), fg="#1DB954", bg="#181818", anchor="w"
        )
        self.status_lbl.pack(fill=tk.X, pady=(2, 6))

        # Seek Slider + Timestamps
        seek_frame = tk.Frame(player_card, bg="#181818")
        seek_frame.pack(fill=tk.X)

        self.cur_time_lbl = tk.Label(
            seek_frame, text="0:00", font=("Segoe UI", 8), fg="#b3b3b3", bg="#181818"
        )
        self.cur_time_lbl.pack(side=tk.LEFT)

        self.seek_slider = tk.Scale(
            seek_frame, from_=0, to=100, orient=tk.HORIZONTAL, showvalue=False,
            bg="#181818", troughcolor="#404040", activebackground="#1DB954",
            highlightthickness=0, bd=0, sliderlength=12
        )
        self.seek_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.seek_slider.bind("<ButtonPress-1>", lambda e: setattr(self, "user_dragging_seek", True))
        self.seek_slider.bind("<ButtonRelease-1>", self.on_seek_release)

        self.tot_time_lbl = tk.Label(
            seek_frame, text="0:00", font=("Segoe UI", 8), fg="#b3b3b3", bg="#181818"
        )
        self.tot_time_lbl.pack(side=tk.RIGHT)

        # Playback Controls & Volume Row
        ctrl_row = tk.Frame(player_card, bg="#181818")
        ctrl_row.pack(fill=tk.X, pady=(8, 0))

        tk.Button(
            ctrl_row, text="⏮ Prev", command=self.play_prev_track,
            font=("Segoe UI", 9), bg="#282828", fg="#ffffff", relief="flat", padx=8
        ).pack(side=tk.LEFT, padx=(0, 4))

        self.play_btn = tk.Button(
            ctrl_row, text="▶ Play", command=self.toggle_play_pause,
            font=("Segoe UI", 9, "bold"), bg="#1DB954", fg="#000000", relief="flat", padx=14
        )
        self.play_btn.pack(side=tk.LEFT, padx=4)

        tk.Button(
            ctrl_row, text="⏭ Next", command=self.play_next_track,
            font=("Segoe UI", 9), bg="#282828", fg="#ffffff", relief="flat", padx=8
        ).pack(side=tk.LEFT, padx=4)

        # Volume Control
        self.vol_slider = tk.Scale(
            ctrl_row, from_=0, to=100, orient=tk.HORIZONTAL, showvalue=False,
            bg="#181818", troughcolor="#404040", activebackground="#1DB954",
            highlightthickness=0, bd=0, length=80, sliderlength=10
        )
        self.vol_slider.set(int(self.volume * 100))
        self.vol_slider.pack(side=tk.RIGHT)
        self.vol_slider.bind("<ButtonRelease-1>", self.on_volume_change)

        tk.Label(
            ctrl_row, text="🔊", font=("Segoe UI", 9), fg="#b3b3b3", bg="#181818"
        ).pack(side=tk.RIGHT, padx=(8, 2))

        # Bottom Hotkey Customization Bar
        hk_frame = tk.Frame(self.root, bg="#121212")
        hk_frame.pack(fill=tk.X, padx=15, pady=(0, 8))

        self.hk_label = tk.Label(
            hk_frame, text=f"Global Play/Pause Key: [{self.hotkey}]",
            font=("Segoe UI", 8), fg="#b3b3b3", bg="#121212"
        )
        self.hk_label.pack(side=tk.LEFT)

        self.hk_btn = tk.Button(
            hk_frame, text="Change Key", command=self.listen_for_hotkey,
            font=("Segoe UI", 8), bg="#282828", fg="#ffffff", relief="flat", padx=6
        )
        self.hk_btn.pack(side=tk.RIGHT)

    def clear_placeholder(self):
        if "Search any song" in self.search_entry.get():
            self.search_entry.delete(0, tk.END)

    def update_status(self, text, color="#1DB954"):
        self.root.after(0, lambda: self.status_lbl.config(text=text, fg=color))

    def update_now_playing(self, text):
        short = text if len(text) <= 48 else text[:45] + "..."
        self.root.after(0, lambda: self.now_playing_lbl.config(text=short))

    # --- GLOBAL HOTKEY ---
    def listen_for_hotkey(self):
        self.waiting_for_hotkey = True
        self.hk_btn.config(text="Press any key...", bg="#1DB954", fg="#000000")

    def on_key_event(self, event):
        if event.event_type != keyboard.KEY_DOWN:
            return
        if self.waiting_for_hotkey:
            self.hotkey = event.name
            self.waiting_for_hotkey = False
            self.root.after(0, lambda: self.hk_label.config(text=f"Global Play/Pause Key: [{self.hotkey}]"))
            self.root.after(0, lambda: self.hk_btn.config(text="Change Key", bg="#282828", fg="#ffffff"))
            return

        is_target = (event.name == self.hotkey) or (
            self.hotkey == "left ctrl" and event.name == "ctrl"
        )
        if is_target:
            self.root.after(0, self.toggle_play_pause)

    # --- SEARCH & OFFLINE LIBRARY ---
    def show_cached_library(self):
        self.tracks = []
        self.song_listbox.delete(0, tk.END)
        for vid, info in self.offline_library.items():
            if os.path.exists(info.get("file", "")):
                self.tracks.append({
                    "id": vid,
                    "title": info["title"],
                    "duration": info.get("duration", 0)
                })
                size_mb = info.get("size_mb", 0.0)
                self.song_listbox.insert(tk.END, f"💾 [0 MB Offline] {info['title']} ({size_mb:.1f} MB cached)")

        if not self.tracks:
            self.song_listbox.insert(tk.END, "Your offline cache is empty. Search for any song above!")

    def search_music(self):
        query = self.search_entry.get().strip()
        if not query or "Search any song" in query or self.is_loading:
            return
        self.update_status(f"🔍 Searching library for '{query}'...", "#f59e0b")
        threading.Thread(target=self.search_thread, args=(query,), daemon=True).start()

    def search_thread(self, query):
        try:
            ydl_opts = {
                "extract_flat": True,
                "quiet": True,
                "noplaylist": True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch10:{query}", download=False)
                entries = info.get("entries", [])

            results = []
            for e in entries:
                if not e or not e.get("id"):
                    continue
                results.append({
                    "id": e["id"],
                    "title": e.get("title", "Unknown Track"),
                    "duration": e.get("duration") or 0
                })

            self.root.after(0, self.populate_search_results, results)
            self.update_status(f"✅ Found {len(results)} tracks (Double-click to stream/cache)")
        except Exception as e:
            self.update_status(f"❌ Search error: {e}", "#ef4444")

    def populate_search_results(self, results):
        self.tracks = results
        self.song_listbox.delete(0, tk.END)
        for idx, t in enumerate(results, start=1):
            dur = self.format_time(t["duration"]) if t["duration"] else "--:--"
            cached_tag = "💾 [Cached 0 MB] " if t["id"] in self.offline_library else "🎵 "
            self.song_listbox.insert(tk.END, f"{idx}. {cached_tag}{t['title']}  [{dur}]")

    # --- LOW-DATA STREAMING & SMART CACHE ENGINE ---
    def play_selected_track(self):
        sel = self.song_listbox.curselection()
        if not sel or not self.tracks:
            return
        self.current_index = sel[0]
        if self.current_index < len(self.tracks):
            self.load_and_play_track(self.tracks[self.current_index])

    def play_next_track(self):
        if not self.tracks:
            return
        self.current_index = (self.current_index + 1) % len(self.tracks)
        self.song_listbox.selection_clear(0, tk.END)
        self.song_listbox.selection_set(self.current_index)
        self.load_and_play_track(self.tracks[self.current_index])

    def play_prev_track(self):
        if not self.tracks:
            return
        self.current_index = (self.current_index - 1) % len(self.tracks)
        self.song_listbox.selection_clear(0, tk.END)
        self.song_listbox.selection_set(self.current_index)
        self.load_and_play_track(self.tracks[self.current_index])

    def load_and_play_track(self, track):
        if self.is_loading:
            return
        self.stop_playback()
        threading.Thread(target=self.stream_or_cache_thread, args=(track,), daemon=True).start()

    def stream_or_cache_thread(self, track):
        self.is_loading = True
        vid = track["id"]
        title = track["title"]
        self.update_now_playing(title)

        try:
            # 1. Check if song is already in local Smart Cache (0 MB internet data!)
            cached_info = self.offline_library.get(vid)
            file_path = cached_info["file"] if cached_info else None

            if file_path and os.path.exists(file_path):
                self.update_status("⚡ Playing from Smart Cache (0.0 MB data used!)")
                self.root.after(
                    0, lambda: self.data_badge.config(text="Data Used: 0.0 MB (Played from Cache)")
                )
            else:
                # 2. Download ONLY the ultra-efficient Opus/M4A audio stream (zero video data!)
                is_ultra_saver = "Ultra Data Saver" in self.quality_var.get()
                fmt = "bestaudio[abr<=70]/bestaudio[abr<=128]/bestaudio" if is_ultra_saver else "bestaudio[abr<=135]/bestaudio"

                self.update_status("⏬ Streaming low-data Opus/AAC audio...", "#3b82f6")
                out_template = os.path.join(CACHE_DIR, f"{vid}.%(ext)s")

                ydl_opts = {
                    "format": fmt,
                    "outtmpl": out_template,
                    "quiet": True,
                    "noplaylist": True,
                }
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([f"https://www.youtube.com/watch?v={vid}"])

                matches = glob.glob(os.path.join(CACHE_DIR, f"{vid}.*"))
                if not matches:
                    raise RuntimeError("Audio stream file could not be saved.")
                file_path = matches[0]
                size_mb = os.path.getsize(file_path) / (1024 * 1024)

                # Save to offline cache index
                self.offline_library[vid] = {
                    "title": title,
                    "file": file_path,
                    "size_mb": round(size_mb, 2),
                    "duration": track.get("duration", 0)
                }
                self.save_library()
                self.root.after(
                    0, lambda s=size_mb: self.data_badge.config(text=f"Streamed: {s:.2f} MB (Cached for 0 MB replay)")
                )

            # 3. Decode to 44.1 kHz True Stereo Float32 via PyAV
            self.update_status("🎵 Decoding 44.1 kHz HQ Stereo...", "#1DB954")
            self.audio_data = self.decode_hq_stereo(file_path)
            self.duration = len(self.audio_data) / SAMPLE_RATE
            self.pause_offset = 0.0

            self.root.after(0, lambda: self.tot_time_lbl.config(text=self.format_time(self.duration)))
            self.root.after(0, lambda: self.seek_slider.config(to=max(1, int(self.duration))))

            self.is_loading = False
            self.start_playback()

        except Exception as e:
            self.is_loading = False
            self.update_status(f"❌ Playback error: {e}", "#ef4444")

    @staticmethod
    def decode_hq_stereo(file_path):
        """Decodes any Opus/WebM/M4A/MP3 file into a 44.1kHz Stereo (N, 2) float32 numpy array."""
        container = av.open(file_path)
        audio_stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="stereo", rate=SAMPLE_RATE)
        chunks = []

        for frame in container.decode(audio_stream):
            for r_frame in resampler.resample(frame):
                arr = r_frame.to_ndarray().reshape(-1, 2)
                chunks.append(arr)

        for r_frame in resampler.resample(None):
            arr = r_frame.to_ndarray().reshape(-1, 2)
            chunks.append(arr)

        container.close()
        return np.concatenate(chunks, axis=0)

    # --- PLAYBACK, SEEKING & VOLUME CONTROLS ---
    def start_playback(self):
        if self.audio_data is None:
            return

        start_sample = int(self.pause_offset * SAMPLE_RATE)
        if start_sample >= len(self.audio_data):
            self.pause_offset = 0.0
            start_sample = 0

        self.is_playing = True
        self.play_start_time = time.time()
        sd.play(self.audio_data[start_sample:] * self.volume, samplerate=SAMPLE_RATE)
        self.root.after(0, lambda: self.play_btn.config(text="⏸ Pause"))
        self.update_status("▶ Playing HQ 44.1 kHz Stereo • Ad-Free")

    def toggle_play_pause(self):
        if self.audio_data is None:
            self.play_selected_track()
            return

        if self.is_playing:
            self.pause_offset += time.time() - self.play_start_time
            self.is_playing = False
            sd.stop()
            self.root.after(0, lambda: self.play_btn.config(text="▶ Play"))
            self.update_status("⏸ Paused", "#f59e0b")
        else:
            self.start_playback()

    def stop_playback(self):
        self.is_playing = False
        sd.stop()

    def on_seek_release(self, _event=None):
        self.user_dragging_seek = False
        if self.audio_data is None:
            return
        self.pause_offset = float(self.seek_slider.get())
        if self.is_playing:
            self.start_playback()
        else:
            self.cur_time_lbl.config(text=self.format_time(self.pause_offset))

    def on_volume_change(self, _event=None):
        self.volume = self.vol_slider.get() / 100.0
        if self.is_playing and self.audio_data is not None:
            self.pause_offset += time.time() - self.play_start_time
            self.start_playback()

    def update_progress_loop(self):
        if self.is_playing and self.audio_data is not None:
            elapsed = self.pause_offset + (time.time() - self.play_start_time)
            if elapsed >= self.duration:
                # Track finished naturally -> Auto-play next track!
                self.is_playing = False
                self.pause_offset = 0.0
                self.play_next_track()
            else:
                self.cur_time_lbl.config(text=self.format_time(elapsed))
                if not self.user_dragging_seek:
                    self.seek_slider.set(int(elapsed))

        self.root.after(400, self.update_progress_loop)

    @staticmethod
    def format_time(seconds):
        seconds = max(0, int(seconds))
        mins = seconds // 60
        secs = seconds % 60
        return f"{mins}:{secs:02d}"


if __name__ == "__main__":
    root = tk.Tk()
    app = SpotifyFlowApp(root)
    root.mainloop()