import tkinter as tk
from tkinter import ttk, filedialog
import threading
import time
import io
import os
import json
import random
import urllib.request
import urllib.parse
import av
import numpy as np
import sounddevice as sd
from PIL import Image, ImageTk, ImageDraw

# --- AUDIO ENGINE CONFIG ---
SAMPLE_RATE = 44100  # 44.1 kHz CD-Quality Stereo
LIKED_FILE = "liked_songs.json"


class SpotifyCollegeApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Spotify Desktop Clone — College Project (44.1kHz Soothing DSP Engine)")
        self.root.geometry("950x620")
        self.root.minsize(880, 560)
        self.root.configure(bg="#000000")

        # State & Playlists
        self.tracks = []            # Currently displayed track list
        self.liked_tracks = self.load_liked_songs()
        self.local_tracks = []
        self.current_index = -1
        self.current_track = None

        # Audio Buffers (Raw vs DSP-Processed Stereo)
        self.raw_audio = None       # Shape: (N, 2) float32
        self.processed_audio = None # Shape: (N, 2) float32
        self.duration = 0.0
        self.is_playing = False
        self.is_loading = False
        self.pause_offset = 0.0
        self.play_start_time = 0.0
        self.user_dragging_seek = False

        # Player Controls
        self.volume = 0.85
        self.shuffle_on = False
        self.repeat_on = False
        self.dsp_mode = tk.StringVar(value="✨ Ultra Soothing (Warm + Wide Stereo)")

        self.build_ui()

        # Load initial trending catalog on startup
        self.search_catalog("Arijit Singh")
        self.update_progress_loop()

    def load_liked_songs(self):
        if os.path.exists(LIKED_FILE):
            try:
                with open(LIKED_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return []

    def save_liked_songs(self):
        try:
            with open(LIKED_FILE, "w", encoding="utf-8") as f:
                json.dump(self.liked_tracks, f, indent=2)
        except Exception:
            pass

    # =========================================================================
    # 1. SPOTIFY DESKTOP UI ARCHITECTURE (SIDEBAR + MAIN TABLE + BOTTOM PLAYER)
    # =========================================================================
    def build_ui(self):
        # Main Upper Container (Sidebar + Content)
        upper_frame = tk.Frame(self.root, bg="#000000")
        upper_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(6, 0))

        # --- LEFT SIDEBAR ---
        sidebar = tk.Frame(upper_frame, bg="#121212", width=220, padx=14, pady=14)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))
        sidebar.pack_propagate(False)

        tk.Label(
            sidebar, text="🟢 Spotify Studio",
            font=("Segoe UI", 14, "bold"), fg="#1DB954", bg="#121212"
        ).pack(anchor="w", pady=(0, 16))

        self.create_nav_btn(sidebar, "🏠  Home / Trending", lambda: self.search_catalog("Top Hits"))
        self.create_nav_btn(sidebar, "❤️  Liked Songs", self.show_liked_songs)
        self.create_nav_btn(sidebar, "📁  Import Local Music", self.import_local_files)

        tk.Frame(sidebar, bg="#282828", height=1).pack(fill=tk.X, pady=14)

        # Quick Artist Categories
        tk.Label(
            sidebar, text="QUICK DISCOVER",
            font=("Segoe UI", 8, "bold"), fg="#b3b3b3", bg="#121212"
        ).pack(anchor="w", pady=(0, 6))

        for artist in ["Arijit Singh", "The Weeknd", "A.R. Rahman", "Coldplay", "Taylor Swift", "Lo-Fi Beats"]:
            btn = tk.Button(
                sidebar, text=f"🎵 {artist}",
                command=lambda a=artist: self.search_catalog(a),
                font=("Segoe UI", 9), fg="#d1d5db", bg="#121212",
                activebackground="#282828", activeforeground="#ffffff",
                relief="flat", anchor="w", padx=6, pady=3
            )
            btn.pack(fill=tk.X, pady=1)

        tk.Frame(sidebar, bg="#282828", height=1).pack(fill=tk.X, pady=14)

        # Ultra Soothing DSP Selector in Sidebar
        tk.Label(
            sidebar, text="SOOTHING AUDIO DSP",
            font=("Segoe UI", 8, "bold"), fg="#1DB954", bg="#121212"
        ).pack(anchor="w", pady=(0, 6))

        dsp_presets = [
            "✨ Ultra Soothing (Warm + Wide Stereo)",
            "🌸 Velvet Lo-Fi (Soft Highs & Relaxing)",
            "🎧 Deep Bass Boost (Warm Sub-Bass)",
            "💎 Studio Reference (Flat 44.1kHz)"
        ]
        self.dsp_menu = ttk.Combobox(
            sidebar, textvariable=self.dsp_mode, values=dsp_presets,
            state="readonly", font=("Segoe UI", 8)
        )
        self.dsp_menu.pack(fill=tk.X)
        self.dsp_menu.bind("<<ComboboxSelected>>", self.on_dsp_change)

        # --- CENTER MAIN CONTENT AREA ---
        main_area = tk.Frame(upper_frame, bg="#121212", padx=18, pady=14)
        main_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Top Search Row
        top_bar = tk.Frame(main_area, bg="#121212")
        top_bar.pack(fill=tk.X, pady=(0, 12))

        self.search_entry = tk.Entry(
            top_bar, font=("Segoe UI", 10), bg="#282828", fg="#ffffff",
            insertbackground="white", relief="flat"
        )
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        self.search_entry.insert(0, "Search any song, artist, or album...")
        self.search_entry.bind("<FocusIn>", lambda e: self.clear_search_placeholder())
        self.search_entry.bind("<Return>", lambda e: self.search_catalog(self.search_entry.get()))

        tk.Button(
            top_bar, text="🔍 Search Catalog",
            command=lambda: self.search_catalog(self.search_entry.get()),
            font=("Segoe UI", 9, "bold"), bg="#1DB954", fg="#000000",
            relief="flat", padx=14, pady=5
        ).pack(side=tk.LEFT)

        self.like_btn = tk.Button(
            top_bar, text="♡ Like Song", command=self.toggle_like_current,
            font=("Segoe UI", 9, "bold"), bg="#282828", fg="#ffffff",
            relief="flat", padx=12, pady=5
        )
        self.like_btn.pack(side=tk.RIGHT, padx=(8, 0))

        # Section Banner Title
        self.section_title = tk.Label(
            main_area, text="Global Music Catalog",
            font=("Segoe UI", 15, "bold"), fg="#ffffff", bg="#121212", anchor="w"
        )
        self.section_title.pack(fill=tk.X, pady=(0, 8))

        # Styled Track Table (Treeview)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Spotify.Treeview",
            background="#181818",
            foreground="#ffffff",
            fieldbackground="#181818",
            rowheight=30,
            borderwidth=0,
            font=("Segoe UI", 9)
        )
        style.configure(
            "Spotify.Treeview.Heading",
            background="#202020",
            foreground="#b3b3b3",
            borderwidth=0,
            font=("Segoe UI", 9, "bold")
        )
        style.map("Spotify.Treeview", background=[("selected", "#1DB954")], foreground=[("selected", "#000000")])

        table_frame = tk.Frame(main_area, bg="#181818")
        table_frame.pack(fill=tk.BOTH, expand=True)

        cols = ("#", "Title", "Artist", "Album", "Time")
        self.tree = ttk.Treeview(
            table_frame, columns=cols, show="headings",
            style="Spotify.Treeview", selectmode="browse"
        )
        self.tree.heading("#", text="#")
        self.tree.heading("Title", text="TITLE")
        self.tree.heading("Artist", text="ARTIST")
        self.tree.heading("Album", text="ALBUM")
        self.tree.heading("Time", text="⏱")

        self.tree.column("#", width=36, anchor="center", stretch=False)
        self.tree.column("Title", width=230, anchor="w")
        self.tree.column("Artist", width=160, anchor="w")
        self.tree.column("Album", width=160, anchor="w")
        self.tree.column("Time", width=55, anchor="center", stretch=False)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.tree.bind("<Double-1>", lambda e: self.play_selected_row())
        self.tree.bind("<Return>", lambda e: self.play_selected_row())

        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.configure(yscrollcommand=scroll.set)

        # --- BOTTOM PERSISTENT NOW-PLAYING BAR ---
        bottom_bar = tk.Frame(self.root, bg="#181818", height=92, padx=16, pady=10)
        bottom_bar.pack(side=tk.BOTTOM, fill=tk.X)
        bottom_bar.pack_propagate(False)

        # Left: Album Artwork + Song & Artist Info
        left_info = tk.Frame(bottom_bar, bg="#181818", width=270)
        left_info.pack(side=tk.LEFT, fill=tk.Y)
        left_info.pack_propagate(False)

        self.default_art = self.make_placeholder_art()
        self.art_label = tk.Label(left_info, image=self.default_art, bg="#181818", bd=0)
        self.art_label.pack(side=tk.LEFT, padx=(0, 12))

        meta_frame = tk.Frame(left_info, bg="#181818")
        meta_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=10)

        self.now_title_lbl = tk.Label(
            meta_frame, text="Select a song to play",
            font=("Segoe UI", 10, "bold"), fg="#ffffff", bg="#181818", anchor="w"
        )
        self.now_title_lbl.pack(fill=tk.X)

        self.now_artist_lbl = tk.Label(
            meta_frame, text="Ultra Soothing 44.1kHz DSP Engine",
            font=("Segoe UI", 8), fg="#b3b3b3", bg="#181818", anchor="w"
        )
        self.now_artist_lbl.pack(fill=tk.X)

        # Center: Transport Buttons + Seek Bar
        center_ctrl = tk.Frame(bottom_bar, bg="#181818")
        center_ctrl.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=20)

        btn_row = tk.Frame(center_ctrl, bg="#181818")
        btn_row.pack(pady=(0, 4))

        self.shuffle_btn = tk.Button(
            btn_row, text="🔀", command=self.toggle_shuffle,
            font=("Segoe UI", 9), bg="#181818", fg="#b3b3b3", relief="flat", padx=6
        )
        self.shuffle_btn.pack(side=tk.LEFT, padx=4)

        tk.Button(
            btn_row, text="⏮", command=self.play_prev,
            font=("Segoe UI", 10), bg="#181818", fg="#ffffff", relief="flat", padx=8
        ).pack(side=tk.LEFT, padx=4)

        self.play_btn = tk.Button(
            btn_row, text="▶ Play", command=self.toggle_play_pause,
            font=("Segoe UI", 9, "bold"), bg="#1DB954", fg="#000000",
            relief="flat", padx=16, pady=3
        )
        self.play_btn.pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_row, text="⏭", command=self.play_next,
            font=("Segoe UI", 10), bg="#181818", fg="#ffffff", relief="flat", padx=8
        ).pack(side=tk.LEFT, padx=4)

        self.repeat_btn = tk.Button(
            btn_row, text="🔁", command=self.toggle_repeat,
            font=("Segoe UI", 9), bg="#181818", fg="#b3b3b3", relief="flat", padx=6
        )
        self.repeat_btn.pack(side=tk.LEFT, padx=4)

        # Seek Bar Row
        seek_row = tk.Frame(center_ctrl, bg="#181818")
        seek_row.pack(fill=tk.X)

        self.cur_time_lbl = tk.Label(
            seek_row, text="0:00", font=("Segoe UI", 8), fg="#b3b3b3", bg="#181818"
        )
        self.cur_time_lbl.pack(side=tk.LEFT)

        self.seek_slider = tk.Scale(
            seek_row, from_=0, to=100, orient=tk.HORIZONTAL, showvalue=False,
            bg="#181818", troughcolor="#404040", activebackground="#1DB954",
            highlightthickness=0, bd=0, sliderlength=12
        )
        self.seek_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.seek_slider.bind("<ButtonPress-1>", lambda e: setattr(self, "user_dragging_seek", True))
        self.seek_slider.bind("<ButtonRelease-1>", self.on_seek_release)

        self.tot_time_lbl = tk.Label(
            seek_row, text="0:00", font=("Segoe UI", 8), fg="#b3b3b3", bg="#181818"
        )
        self.tot_time_lbl.pack(side=tk.RIGHT)

        # Right: Status & Volume Control
        right_ctrl = tk.Frame(bottom_bar, bg="#181818", width=200)
        right_ctrl.pack(side=tk.RIGHT, fill=tk.Y)
        right_ctrl.pack_propagate(False)

        self.status_badge = tk.Label(
            right_ctrl, text="✨ Soothing DSP Ready",
            font=("Segoe UI", 8, "bold"), fg="#1DB954", bg="#181818"
        )
        self.status_badge.pack(anchor="e", pady=(4, 6))

        vol_row = tk.Frame(right_ctrl, bg="#181818")
        vol_row.pack(anchor="e")

        tk.Label(vol_row, text="🔊", font=("Segoe UI", 9), fg="#b3b3b3", bg="#181818").pack(side=tk.LEFT, padx=4)

        self.vol_slider = tk.Scale(
            vol_row, from_=0, to=100, orient=tk.HORIZONTAL, showvalue=False,
            bg="#181818", troughcolor="#404040", activebackground="#1DB954",
            highlightthickness=0, bd=0, length=100, sliderlength=10
        )
        self.vol_slider.set(int(self.volume * 100))
        self.vol_slider.pack(side=tk.LEFT)
        self.vol_slider.bind("<ButtonRelease-1>", self.on_volume_change)

    def create_nav_btn(self, parent, text, command):
        btn = tk.Button(
            parent, text=text, command=command,
            font=("Segoe UI", 10, "bold"), fg="#ffffff", bg="#121212",
            activebackground="#282828", activeforeground="#1DB954",
            relief="flat", anchor="w", padx=8, pady=6
        )
        btn.pack(fill=tk.X, pady=2)

    @staticmethod
    def make_placeholder_art():
        img = Image.new("RGB", (64, 64), color="#282828")
        draw = ImageDraw.Draw(img)
        draw.ellipse((16, 16, 48, 48), outline="#1DB954", width=3)
        return ImageTk.PhotoImage(img)

    def clear_search_placeholder(self):
        if "Search any song" in self.search_entry.get():
            self.search_entry.delete(0, tk.END)

    def set_status(self, text, color="#1DB954"):
        self.root.after(0, lambda: self.status_badge.config(text=text, fg=color))

    # =========================================================================
    # 2. CATALOG SEARCH API & LOCAL FILE IMPORTER
    # =========================================================================
    def search_catalog(self, query):
        query = query.strip()
        if not query or "Search any song" in query:
            return
        self.section_title.config(text=f"Catalog Results for '{query}'")
        self.set_status("🔍 Searching catalog...", "#f59e0b")
        threading.Thread(target=self.fetch_catalog_thread, args=(query,), daemon=True).start()

    def fetch_catalog_thread(self, query):
        try:
            encoded = urllib.parse.quote(query)
            url = f"https://itunes.apple.com/search?term={encoded}&media=music&entity=song&limit=25"
            req = urllib.request.Request(url, headers={"User-Agent": "SpotifyCollegeProject/1.0"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            results = []
            for item in data.get("results", []):
                if not item.get("previewUrl"):
                    continue
                dur_sec = int(item.get("trackTimeMillis", 30000) / 1000)
                results.append({
                    "id": str(item.get("trackId")),
                    "title": item.get("trackName", "Unknown Title"),
                    "artist": item.get("artistName", "Unknown Artist"),
                    "album": item.get("collectionName", "Single"),
                    "duration_str": self.format_time(dur_sec),
                    "stream_url": item.get("previewUrl"),
                    "artwork_url": item.get("artworkUrl100"),
                    "is_local": False
                })

            self.root.after(0, self.populate_table, results)
            self.set_status(f"✅ Loaded {len(results)} tracks")
        except Exception as e:
            self.set_status("❌ Network error", "#ef4444")

    def import_local_files(self):
        files = filedialog.askopenfilenames(
            title="Select Full-Length Audio Files",
            filetypes=[("Audio Files", "*.mp3 *.wav *.flac *.m4a *.ogg")]
        )
        if not files:
            return

        for path in files:
            name = os.path.splitext(os.path.basename(path))[0]
            self.local_tracks.append({
                "id": path,
                "title": name,
                "artist": "Local Artist (Full Track)",
                "album": "Local PC Library",
                "duration_str": "Full",
                "stream_url": path,
                "artwork_url": None,
                "is_local": True
            })

        self.section_title.config(text="📁 Local Music Library (Full Tracks)")
        self.populate_table(self.local_tracks)

    def show_liked_songs(self):
        self.section_title.config(text="❤️ Liked Songs Playlist")
        self.populate_table(self.liked_tracks)

    def toggle_like_current(self):
        if not self.current_track:
            return
        ids = [t["id"] for t in self.liked_tracks]
        if self.current_track["id"] in ids:
            self.liked_tracks = [t for t in self.liked_tracks if t["id"] != self.current_track["id"]]
            self.like_btn.config(text="♡ Like Song", fg="#ffffff")
            self.set_status("Removed from Liked Songs", "#f59e0b")
        else:
            self.liked_tracks.append(self.current_track)
            self.like_btn.config(text="❤️ Liked", fg="#1DB954")
            self.set_status("Added to ❤️ Liked Songs!")
        self.save_liked_songs()

    def populate_table(self, track_list):
        self.tracks = track_list
        for row in self.tree.get_children():
            self.tree.delete(row)

        for idx, t in enumerate(track_list, start=1):
            self.tree.insert(
                "", tk.END, iid=str(idx - 1),
                values=(idx, t["title"], t["artist"], t["album"], t["duration_str"])
            )

    # =========================================================================
    # 3. "ULTRA SOOTHING" NUMPY DSP AUDIO ENGINE (44.1 kHz STEREO)
    # =========================================================================
    def apply_soothing_dsp(self, raw_stereo):
        """
        Real-time Digital Signal Processing (DSP) in NumPy:
        Applies Mid-Side Stereo Widening, Low-Pass Warmth Filtering, and Soft Tube Saturation.
        """
        mode = self.dsp_mode.get()
        if "Studio Reference" in mode:
            return raw_stereo.copy()

        left = raw_stereo[:, 0]
        right = raw_stereo[:, 1]

        # 1. Mid-Side Decomposition for Stereo Soundstage Control
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)

        # 2. Extract Warm Low/Mid Frequencies via Fast Moving-Average Low-Pass Filter
        kernel_size = 64  # ~700 Hz warm low-pass cutoff at 44.1 kHz
        kernel = np.ones(kernel_size, dtype=np.float32) / kernel_size
        warm_bass = np.convolve(mid, kernel, mode="same")
        crisp_highs_l = left - warm_bass
        crisp_highs_r = right - warm_bass

        if "Ultra Soothing" in mode:
            # Boost warm body (+35%), soften harsh treble (0.82x), and widen stereo stage (1.35x)
            wide_side = side * 1.35
            out_l = warm_bass * 1.35 + crisp_highs_l * 0.82 + wide_side * 0.25
            out_r = warm_bass * 1.35 + crisp_highs_r * 0.82 - wide_side * 0.25
        elif "Velvet Lo-Fi" in mode:
            # Smooth out high frequencies strongly for a relaxing, mellow study sound
            out_l = warm_bass * 1.25 + crisp_highs_l * 0.50
            out_r = warm_bass * 1.25 + crisp_highs_r * 0.50
        elif "Deep Bass Boost" in mode:
            # Strong low-end punch (+75% bass warmth)
            out_l = warm_bass * 1.75 + crisp_highs_l * 0.95
            out_r = warm_bass * 1.75 + crisp_highs_r * 0.95
        else:
            return raw_stereo.copy()

        stereo_out = np.column_stack((out_l, out_r))
        # 3. Analog-style soft saturation (np.tanh) prevents harsh digital clipping
        return np.tanh(stereo_out).astype(np.float32)

    def on_dsp_change(self, _event=None):
        if self.raw_audio is None:
            return
        if self.is_playing:
            self.pause_offset += time.time() - self.play_start_time
        self.processed_audio = self.apply_soothing_dsp(self.raw_audio)
        self.set_status("✨ Soothing DSP Updated!")
        if self.is_playing:
            self.start_playback()

    # =========================================================================
    # 4. STREAMING, DECODING & TRANSPORT CONTROLS
    # =========================================================================
    def play_selected_row(self):
        sel = self.tree.selection()
        if not sel:
            return
        self.current_index = int(sel[0])
        if 0 <= self.current_index < len(self.tracks):
            self.load_and_play(self.tracks[self.current_index])

    def load_and_play(self, track):
        if self.is_loading:
            return
        self.stop_playback()
        self.current_track = track

        # Update Now Playing labels & Like button state
        self.now_title_lbl.config(text=track["title"][:32])
        self.now_artist_lbl.config(text=track["artist"][:36])
        liked_ids = [t["id"] for t in self.liked_tracks]
        if track["id"] in liked_ids:
            self.like_btn.config(text="❤️ Liked", fg="#1DB954")
        else:
            self.like_btn.config(text="♡ Like Song", fg="#ffffff")

        threading.Thread(target=self.load_audio_thread, args=(track,), daemon=True).start()

    def load_audio_thread(self, track):
        self.is_loading = True
        self.set_status("⏬ Loading 44.1kHz stream...", "#3b82f6")

        try:
            # Fetch Album Cover Artwork in parallel
            if track.get("artwork_url"):
                threading.Thread(
                    target=self.load_artwork_thread, args=(track["artwork_url"],), daemon=True
                ).start()
            else:
                self.root.after(0, lambda: self.art_label.config(image=self.default_art))

            # Decode Audio Stream (HTTP stream or Local file) into 44.1 kHz Stereo
            if track["is_local"]:
                source = track["stream_url"]
            else:
                req = urllib.request.Request(
                    track["stream_url"], headers={"User-Agent": "SpotifyCollegeProject/1.0"}
                )
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    source = io.BytesIO(resp.read())

            self.raw_audio = self.decode_stereo_44k(source)
            self.processed_audio = self.apply_soothing_dsp(self.raw_audio)
            self.duration = len(self.processed_audio) / SAMPLE_RATE
            self.pause_offset = 0.0

            self.root.after(0, lambda: self.tot_time_lbl.config(text=self.format_time(self.duration)))
            self.root.after(0, lambda: self.seek_slider.config(to=max(1, int(self.duration))))

            self.is_loading = False
            self.start_playback()

        except Exception as e:
            self.is_loading = False
            self.set_status("❌ Playback failed", "#ef4444")

    def load_artwork_thread(self, url):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SpotifyCollegeProject/1.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                img_data = resp.read()
            pil_img = Image.open(io.BytesIO(img_data)).resize((64, 64))
            photo = ImageTk.PhotoImage(pil_img)
            self.root.after(0, self.set_artwork, photo)
        except Exception:
            pass

    def set_artwork(self, photo):
        self.art_label.config(image=photo)
        self.art_label.image = photo

    @staticmethod
    def decode_stereo_44k(source):
        container = av.open(source)
        audio_stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="stereo", rate=SAMPLE_RATE)
        chunks = []

        for frame in container.decode(audio_stream):
            for r_frame in resampler.resample(frame):
                chunks.append(r_frame.to_ndarray().reshape(-1, 2))

        for r_frame in resampler.resample(None):
            chunks.append(r_frame.to_ndarray().reshape(-1, 2))

        container.close()
        return np.concatenate(chunks, axis=0)

    def start_playback(self):
        if self.processed_audio is None:
            return
        start_sample = int(self.pause_offset * SAMPLE_RATE)
        if start_sample >= len(self.processed_audio):
            self.pause_offset = 0.0
            start_sample = 0

        self.is_playing = True
        self.play_start_time = time.time()
        sd.play(self.processed_audio[start_sample:] * self.volume, samplerate=SAMPLE_RATE)
        self.root.after(0, lambda: self.play_btn.config(text="⏸ Pause"))
        self.set_status("✨ Soothing 44.1kHz Active")

    def toggle_play_pause(self):
        if self.processed_audio is None:
            self.play_selected_row()
            return
        if self.is_playing:
            self.pause_offset += time.time() - self.play_start_time
            self.is_playing = False
            sd.stop()
            self.root.after(0, lambda: self.play_btn.config(text="▶ Play"))
            self.set_status("⏸ Paused", "#f59e0b")
        else:
            self.start_playback()

    def stop_playback(self):
        self.is_playing = False
        sd.stop()

    def play_next(self):
        if not self.tracks:
            return
        if self.shuffle_on:
            self.current_index = random.randint(0, len(self.tracks) - 1)
        else:
            self.current_index = (self.current_index + 1) % len(self.tracks)
        self.tree.selection_set(str(self.current_index))
        self.load_and_play(self.tracks[self.current_index])

    def play_prev(self):
        if not self.tracks:
            return
        self.current_index = (self.current_index - 1) % len(self.tracks)
        self.tree.selection_set(str(self.current_index))
        self.load_and_play(self.tracks[self.current_index])

    def toggle_shuffle(self):
        self.shuffle_on = not self.shuffle_on
        self.shuffle_btn.config(fg="#1DB954" if self.shuffle_on else "#b3b3b3")

    def toggle_repeat(self):
        self.repeat_on = not self.repeat_on
        self.repeat_btn.config(fg="#1DB954" if self.repeat_on else "#b3b3b3")

    def on_seek_release(self, _event=None):
        self.user_dragging_seek = False
        if self.processed_audio is None:
            return
        self.pause_offset = float(self.seek_slider.get())
        if self.is_playing:
            self.start_playback()
        else:
            self.cur_time_lbl.config(text=self.format_time(self.pause_offset))

    def on_volume_change(self, _event=None):
        self.volume = self.vol_slider.get() / 100.0
        if self.is_playing and self.processed_audio is not None:
            self.pause_offset += time.time() - self.play_start_time
            self.start_playback()

    def update_progress_loop(self):
        if self.is_playing and self.processed_audio is not None:
            elapsed = self.pause_offset + (time.time() - self.play_start_time)
            if elapsed >= self.duration:
                self.is_playing = False
                self.pause_offset = 0.0
                if self.repeat_on:
                    self.start_playback()
                else:
                    self.play_next()
            else:
                self.cur_time_lbl.config(text=self.format_time(elapsed))
                if not self.user_dragging_seek:
                    self.seek_slider.set(int(elapsed))

        self.root.after(350, self.update_progress_loop)

    @staticmethod
    def format_time(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"


if __name__ == "__main__":
    root = tk.Tk()
    app = SpotifyCollegeApp(root)
    root.mainloop()