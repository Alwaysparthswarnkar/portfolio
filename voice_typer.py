import tkinter as tk
import threading
import time
import numpy as np
import sounddevice as sd
import keyboard
from faster_whisper import WhisperModel

# --- CONFIGURATION ---
MODEL_SIZE = "base.en"   # Options: "tiny.en", "base.en", "small.en" (or remove .en for multilingual)
DEVICE = "cpu"           # Use "cpu" (works everywhere) or "cuda" (if you have NVIDIA CUDA installed)
COMPUTE_TYPE = "int8"    # "int8" is fast on CPU; use "float16" if using "cuda"
SAMPLE_RATE = 16000


class WhisperFlowApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Voice Typer")
        self.root.geometry("320x190")
        self.root.resizable(False, False)
        # Keep the small window floating on top like Wispr Flow
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#1e1e1e")

        self.hotkey = "left ctrl"
        self.waiting_for_hotkey = False
        self.is_recording = False
        self.is_transcribing = False
        self.model = None

        # --- UI ELEMENTS ---
        self.status_label = tk.Label(
            root, text="⏳ Loading Whisper model...", 
            font=("Segoe UI", 11, "bold"), fg="#f59e0b", bg="#1e1e1e"
        )
        self.status_label.pack(pady=(15, 5))

        self.hotkey_frame = tk.Frame(root, bg="#1e1e1e")
        self.hotkey_frame.pack(pady=5)

        self.hotkey_label = tk.Label(
            self.hotkey_frame, text=f"Hold Key: [{self.hotkey}]", 
            font=("Segoe UI", 10), fg="#ffffff", bg="#1e1e1e"
        )
        self.hotkey_label.pack(side=tk.LEFT, padx=5)

        self.change_btn = tk.Button(
            self.hotkey_frame, text="Change Key", command=self.listen_for_new_hotkey,
            font=("Segoe UI", 9), bg="#333333", fg="#ffffff", relief="flat", padx=8
        )
        self.change_btn.pack(side=tk.LEFT, padx=5)

        self.preview_label = tk.Label(
            root, text="Hold hotkey to speak, release to type.",
            font=("Segoe UI", 9), fg="#888888", bg="#1e1e1e", wraplength=290
        )
        self.preview_label.pack(pady=(10, 5))

        # Load model in background so the window opens immediately
        threading.Thread(target=self.load_model, daemon=True).start()

        # Start global keyboard listener
        keyboard.hook(self.on_key_event)

    def update_status(self, text, color):
        self.root.after(0, lambda: self.status_label.config(text=text, fg=color))

    def update_preview(self, text):
        self.root.after(0, lambda: self.preview_label.config(text=text))

    def load_model(self):
        try:
            self.model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
            self.update_status("🟢 Ready (Hold key to talk)", "#10b981")
        except Exception as e:
            self.update_status("❌ Error loading model", "#ef4444")
            self.update_preview(str(e))

    def listen_for_new_hotkey(self):
        self.waiting_for_hotkey = True
        self.change_btn.config(text="Press any key...", bg="#2563eb")

    def on_key_event(self, event):
        # 1. Handle changing the hotkey
        if self.waiting_for_hotkey and event.event_type == keyboard.KEY_DOWN:
            self.hotkey = event.name
            self.waiting_for_hotkey = False
            self.root.after(0, lambda: self.hotkey_label.config(text=f"Hold Key: [{self.hotkey}]"))
            self.root.after(0, lambda: self.change_btn.config(text="Change Key", bg="#333333"))
            return

        # 2. Check if pressed key matches chosen hotkey
        # (Windows sometimes reports 'left ctrl' simply as 'ctrl')
        is_target_key = (event.name == self.hotkey) or (
            self.hotkey == "left ctrl" and event.name == "ctrl"
        )

        if not is_target_key or self.model is None:
            return

        # 3. Start recording on press, stop and submit on release
        if event.event_type == keyboard.KEY_DOWN:
            if not self.is_recording and not self.is_transcribing:
                self.is_recording = True
                threading.Thread(target=self.record_and_transcribe, daemon=True).start()

        elif event.event_type == keyboard.KEY_UP:
            if self.is_recording:
                self.is_recording = False

    def record_and_transcribe(self):
        self.update_status("🔴 Listening... (Release to submit)", "#ef4444")
        audio_chunks = []

        def callback(indata, frames, time_info, status):
            if self.is_recording:
                audio_chunks.append(indata.copy())

        # Record audio from microphone while key is held down
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback):
            while self.is_recording:
                sd.sleep(30)

        self.is_transcribing = True
        self.update_status("⚡ Transcribing...", "#3b82f6")

        try:
            if not audio_chunks:
                return

            audio_data = np.concatenate(audio_chunks, axis=0).flatten()

            # Ignore accidental super-short taps (< 0.3 seconds)
            if len(audio_data) < SAMPLE_RATE * 0.3:
                return

            # Transcribe directly from memory (no temp wav files needed)
            segments, _ = self.model.transcribe(audio_data, beam_size=5, vad_filter=True)
            text = " ".join(segment.text.strip() for segment in segments).strip()

            if text:
                self.update_preview(f'"{text}"')
                # Small delay to ensure the modifier key (Ctrl) is fully released in Windows
                time.sleep(0.05)
                keyboard.write(text + " ")
            else:
                self.update_preview("(No speech detected)")

        except Exception as e:
            self.update_preview(f"Error: {e}")
        finally:
            self.is_transcribing = False
            self.update_status("🟢 Ready (Hold key to talk)", "#10b981")


if __name__ == "__main__":
    root = tk.Tk()
    app = WhisperFlowApp(root)
    root.mainloop()