import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import json
import os
import re
import ctypes
import urllib.request
import numpy as np
import sounddevice as sd
import keyboard
from faster_whisper import WhisperModel

# --- CORE WHISPER CONFIGURATION ---
MODEL_SIZE = "base.en"   # Try "small.en" or "distil-large-v3" for even higher accuracy
DEVICE = "cpu"           # "cpu" or "cuda" (if NVIDIA GPU + CUDA installed)
COMPUTE_TYPE = "int8"    # "int8" for CPU, "float16" for CUDA
SAMPLE_RATE = 16000
CONFIG_FILE = "wispr_pro_config.json"

DEFAULT_CONFIG = {
    "dictate_key": "left ctrl",
    "command_key": "right ctrl",
    "ai_mode": "Smart Clean (Offline 0ms)",
    "ollama_model": "llama3.2:3b",
    "groq_api_key": "",
    "dictionary": ["Wispr Flow", "Faster Whisper", "Python", "VS Code", "GitHub", "ChatGPT"],
    "snippets": {
        "insert my email": "your.name@example.com",
        "insert my calendar": "https://cal.com/your-link",
        "insert signature": "Best regards,\nYour Name"
    }
}


class WisprFlowProApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Wispr Flow Pro (Local)")
        self.root.geometry("360x270")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#121212")

        self.config = self.load_config()
        self.waiting_for_key = None  # "dictate" or "command"
        self.is_recording = False
        self.is_transcribing = False
        self.hands_free_active = False
        self.command_mode_active = False
        self.last_press_time = 0
        self.ignore_next_release = False
        self.selected_context_text = ""
        self.active_app_title = ""
        self.model = None

        self.build_ui()

        # Load Faster-Whisper in background
        threading.Thread(target=self.load_model, daemon=True).start()

        # Global low-level keyboard hook
        keyboard.hook(self.on_key_event)

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    merged = DEFAULT_CONFIG.copy()
                    merged.update(data)
                    return merged
            except Exception:
                pass
        return DEFAULT_CONFIG.copy()

    def save_config(self):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2)
        except Exception:
            pass

    def build_ui(self):
        # Top Status Pill
        self.status_label = tk.Label(
            self.root, text="⏳ Loading Whisper Engine...",
            font=("Segoe UI", 11, "bold"), fg="#f59e0b", bg="#121212"
        )
        self.status_label.pack(pady=(12, 2))

        self.context_label = tk.Label(
            self.root, text="Hold key to dictate • Double-tap for Hands-Free",
            font=("Segoe UI", 8), fg="#6b7280", bg="#121212"
        )
        self.context_label.pack(pady=(0, 8))

        # AI Mode Selector
        mode_frame = tk.Frame(self.root, bg="#121212")
        mode_frame.pack(pady=4, padx=15, fill=tk.X)

        tk.Label(
            mode_frame, text="Mode:", font=("Segoe UI", 9, "bold"),
            fg="#d1d5db", bg="#121212"
        ).pack(side=tk.LEFT)

        self.mode_var = tk.StringVar(value=self.config["ai_mode"])
        modes = [
            "Smart Clean (Offline 0ms)",
            "Local AI Polish (Ollama)",
            "Cloud AI Polish (Groq API)"
        ]
        self.mode_menu = ttk.Combobox(
            mode_frame, textvariable=self.mode_var, values=modes,
            state="readonly", font=("Segoe UI", 9)
        )
        self.mode_menu.pack(side=tk.LEFT, padx=(8, 0), fill=tk.X, expand=True)
        self.mode_menu.bind("<<ComboboxSelected>>", self.on_mode_change)

        # Hotkey Controls
        keys_frame = tk.Frame(self.root, bg="#1e1e1e", padx=10, pady=8)
        keys_frame.pack(pady=8, padx=15, fill=tk.X)

        # Dictate Key Row
        row1 = tk.Frame(keys_frame, bg="#1e1e1e")
        row1.pack(fill=tk.X, pady=2)
        self.dictate_lbl = tk.Label(
            row1, text=f"🎙 Dictate Key: [{self.config['dictate_key']}]",
            font=("Segoe UI", 9), fg="#ffffff", bg="#1e1e1e"
        )
        self.dictate_lbl.pack(side=tk.LEFT)
        self.dictate_btn = tk.Button(
            row1, text="Change", command=lambda: self.listen_for_key("dictate"),
            font=("Segoe UI", 8), bg="#374151", fg="#ffffff", relief="flat", padx=6
        )
        self.dictate_btn.pack(side=tk.RIGHT)

        # Command Mode Key Row
        row2 = tk.Frame(keys_frame, bg="#1e1e1e")
        row2.pack(fill=tk.X, pady=2)
        self.cmd_lbl = tk.Label(
            row2, text=f"✨ Command Key: [{self.config['command_key']}]",
            font=("Segoe UI", 9), fg="#c084fc", bg="#1e1e1e"
        )
        self.cmd_lbl.pack(side=tk.LEFT)
        self.cmd_btn = tk.Button(
            row2, text="Change", command=lambda: self.listen_for_key("command"),
            font=("Segoe UI", 8), bg="#374151", fg="#ffffff", relief="flat", padx=6
        )
        self.cmd_btn.pack(side=tk.RIGHT)

        # Bottom Preview & Settings Button
        bottom_frame = tk.Frame(self.root, bg="#121212")
        bottom_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=(2, 10))

        self.preview_label = tk.Label(
            bottom_frame, text="Ready for voice input...",
            font=("Segoe UI", 8), fg="#9ca3af", bg="#121212",
            wraplength=250, justify=tk.LEFT, anchor="w"
        )
        self.preview_label.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.settings_btn = tk.Button(
            bottom_frame, text="⚙ Settings", command=self.open_settings,
            font=("Segoe UI", 8, "bold"), bg="#2563eb", fg="#ffffff",
            relief="flat", padx=8, pady=4
        )
        self.settings_btn.pack(side=tk.RIGHT, anchor="se")

    def on_mode_change(self, _event=None):
        self.config["ai_mode"] = self.mode_var.get()
        self.save_config()

    def update_status(self, text, color):
        self.root.after(0, lambda: self.status_label.config(text=text, fg=color))

    def update_preview(self, text):
        short = text if len(text) <= 95 else text[:92] + "..."
        self.root.after(0, lambda: self.preview_label.config(text=short))

    def update_context_badge(self, text):
        self.root.after(0, lambda: self.context_label.config(text=text))

    def load_model(self):
        try:
            self.model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
            self.update_status("🟢 Ready to Flow", "#10b981")
        except Exception as e:
            self.update_status("❌ Model Error", "#ef4444")
            self.update_preview(str(e))

    # --- ACTIVE WINDOW DETECTION (WIN32 API) ---
    def get_active_window_info(self):
        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
        except Exception:
            title = ""

        t_low = title.lower()
        if any(k in t_low for k in ["code", "cursor", "pycharm", "intellij", "terminal", "powershell"]):
            style = "Developer IDE (preserve technical terms, variable casing, concise syntax)"
            badge = "App: Code Editor (Dev Style)"
        elif any(k in t_low for k in ["gmail", "outlook", "mail", "word", "docs", "notion"]):
            style = "Professional Email/Doc (polished grammar, complete sentences, clear paragraphs)"
            badge = "App: Document/Email (Formal Style)"
        elif any(k in t_low for k in ["slack", "whatsapp", "discord", "teams", "telegram"]):
            style = "Chat Message (casual, natural, crisp, conversational)"
            badge = "App: Chat (Conversational Style)"
        else:
            style = "General Writing (clean, natural, well-punctuated)"
            badge = f"App: {title[:28] or 'Desktop'}"

        return style, badge

    # --- CLIPBOARD INSTANT PASTE & RESTORE ---
    def get_clipboard_safe(self):
        result = [None]
        done = threading.Event()

        def _get():
            try:
                result[0] = self.root.clipboard_get()
            except Exception:
                result[0] = None
            done.set()

        self.root.after(0, _get)
        done.wait(timeout=0.5)
        return result[0]

    def set_clipboard_safe(self, text):
        done = threading.Event()

        def _set():
            try:
                self.root.clipboard_clear()
                if text is not None:
                    self.root.clipboard_append(text)
                self.root.update()
            except Exception:
                pass
            done.set()

        self.root.after(0, _set)
        done.wait(timeout=0.5)

    def instant_paste(self, text_to_paste):
        old_clip = self.get_clipboard_safe()
        self.set_clipboard_safe(text_to_paste)
        time.sleep(0.05)
        keyboard.send("ctrl+v")
        time.sleep(0.25)
        if old_clip is not None:
            self.set_clipboard_safe(old_clip)

    def capture_selected_text(self):
        old_clip = self.get_clipboard_safe()
        self.set_clipboard_safe("")
        time.sleep(0.05)
        keyboard.send("ctrl+c")
        time.sleep(0.12)
        copied = self.get_clipboard_safe() or ""
        if old_clip is not None:
            self.set_clipboard_safe(old_clip)
        return copied.strip()

    # --- KEYBOARD HANDLING (PUSH-TO-TALK + HANDS-FREE + COMMAND MODE) ---
    def listen_for_key(self, target):
        self.waiting_for_key = target
        if target == "dictate":
            self.dictate_btn.config(text="Press key...", bg="#2563eb")
        else:
            self.cmd_btn.config(text="Press key...", bg="#9333ea")

    def matches_key(self, event_name, configured_key):
        if event_name == configured_key:
            return True
        if configured_key == "left ctrl" and event_name == "ctrl":
            return True
        return False

    def on_key_event(self, event):
        # 1. Assign new hotkey if waiting
        if self.waiting_for_key and event.event_type == keyboard.KEY_DOWN:
            new_key = event.name
            if self.waiting_for_key == "dictate":
                self.config["dictate_key"] = new_key
                self.root.after(0, lambda: self.dictate_lbl.config(text=f"🎙 Dictate Key: [{new_key}]"))
                self.root.after(0, lambda: self.dictate_btn.config(text="Change", bg="#374151"))
            else:
                self.config["command_key"] = new_key
                self.root.after(0, lambda: self.cmd_lbl.config(text=f"✨ Command Key: [{new_key}]"))
                self.root.after(0, lambda: self.cmd_btn.config(text="Change", bg="#374151"))
            self.waiting_for_key = None
            self.save_config()
            return

        if self.model is None or self.is_transcribing:
            return

        is_dictate = self.matches_key(event.name, self.config["dictate_key"])
        is_command = self.matches_key(event.name, self.config["command_key"])

        if not (is_dictate or is_command):
            return

        # 2. Handle KEY DOWN
        if event.event_type == keyboard.KEY_DOWN:
            # If Hands-Free is currently locked on, tapping the key stops & submits
            if self.hands_free_active and self.is_recording:
                self.hands_free_active = False
                self.ignore_next_release = True
                self.is_recording = False
                return

            if not self.is_recording:
                now = time.time()
                # Check for double-tap on Dictate key (< 0.35s) -> Enable Hands-Free Lock
                if is_dictate and (now - self.last_press_time) < 0.35:
                    self.hands_free_active = True
                else:
                    self.hands_free_active = False

                self.last_press_time = now
                self.command_mode_active = is_command
                self.is_recording = True
                threading.Thread(target=self.record_and_process, daemon=True).start()

        # 3. Handle KEY UP
        elif event.event_type == keyboard.KEY_UP:
            if self.ignore_next_release:
                self.ignore_next_release = False
                return
            if self.is_recording and not self.hands_free_active:
                self.is_recording = False

    # --- RECORDING & TRANSCRIPTION PIPELINE ---
    def record_and_process(self):
        style_hint, badge = self.get_active_window_info()
        self.update_context_badge(badge)

        if self.command_mode_active:
            self.update_status("🟣 Command Mode (Speak instruction)", "#c084fc")
            self.selected_context_text = self.capture_selected_text()
        elif self.hands_free_active:
            self.update_status("🔒 Hands-Free (Tap key to finish)", "#f59e0b")
        else:
            self.update_status("🔴 Listening... (Release to submit)", "#ef4444")

        audio_chunks = []

        def callback(indata, frames, time_info, status):
            if self.is_recording:
                audio_chunks.append(indata.copy())

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback):
            while self.is_recording:
                sd.sleep(25)

        if not audio_chunks:
            self.update_status("🟢 Ready to Flow", "#10b981")
            return

        audio_data = np.concatenate(audio_chunks, axis=0).flatten()

        # Ignore ultra-short accidental taps (< 0.28s) so double-tap works cleanly
        if len(audio_data) < SAMPLE_RATE * 0.28:
            self.update_status("🟢 Ready to Flow", "#10b981")
            return

        self.is_transcribing = True
        self.update_status("⚡ Transcribing...", "#3b82f6")

        try:
            # Bias Whisper toward user's personal dictionary
            vocab = ", ".join(self.config.get("dictionary", []))
            prompt = f"Glossary: {vocab}." if vocab else None

            # beam_size=1 + condition_on_previous_text=False is ~2.5x faster on CPU
            segments, _ = self.model.transcribe(
                audio_data,
                beam_size=1,
                best_of=1,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=True,
                initial_prompt=prompt
            )
            raw_text = " ".join(seg.text.strip() for seg in segments).strip()

            if not raw_text:
                self.update_preview("(No speech detected)")
                return

            # Stage 1: Built-in 0ms Smart Cleanup (Fillers, Backtracking, Snippets, Dictionary)
            cleaned_text = self.smart_rule_cleanup(raw_text)

            # Stage 2: Optional LLM Polish or Command Mode Execution
            final_text = self.apply_ai_brain(cleaned_text, style_hint)

            if final_text:
                self.update_preview(f'"{final_text}"')
                self.instant_paste(final_text + (" " if not self.command_mode_active else ""))

        except Exception as e:
            self.update_preview(f"Error: {e}")
        finally:
            self.is_transcribing = False
            self.command_mode_active = False
            self.update_status("🟢 Ready to Flow", "#10b981")

    # --- STAGE 1: ZERO-LATENCY RULE AUTO-EDITOR ---
    def smart_rule_cleanup(self, text):
        # 1. Check Voice Snippets first
        snippets = self.config.get("snippets", {})
        lower_text = text.lower().strip(" .,!?")
        if lower_text in snippets:
            return snippets[lower_text]
        for cue, expansion in snippets.items():
            pattern = re.compile(re.escape(cue), re.IGNORECASE)
            text = pattern.sub(expansion, text)

        # 2. Handle Self-Corrections ("meet at 4pm, scratch that, 5pm" -> "5pm")
        correction_cues = r"(?:scratch that|actually no|wait no|no wait|never mind that)[,\.\s]+"
        if re.search(correction_cues, text, flags=re.IGNORECASE):
            parts = re.split(correction_cues, text, flags=re.IGNORECASE)
            text = parts[-1].strip()

        # 3. Strip Filler Words ("um", "uh", "er", "ah", "hmm", "you know")
        text = re.sub(r"\b(um+|uh+|er+|ah+|hmm+)\b[,\.\s]*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"(?:^|,\s*)\b(you know|I mean|basically|literally)\b[,\s]*", " ", text, flags=re.IGNORECASE)

        # 4. Remove Accidental Word Stutters ("the the" -> "the")
        text = re.sub(r"\b(\w+)\s+\1\b", r"\1", text, flags=re.IGNORECASE)

        # 5. Spoken Formatting Commands
        text = re.sub(r"\bnew paragraph\b[,\.\s]*", "\n\n", text, flags=re.IGNORECASE)
        text = re.sub(r"\bnew line\b[,\.\s]*", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"\bbullet point\b[,\.\s]*", "\n• ", text, flags=re.IGNORECASE)

        # 6. Enforce Personal Dictionary Casing
        for word in self.config.get("dictionary", []):
            if word.strip():
                pattern = re.compile(r"\b" + re.escape(word.strip()) + r"\b", re.IGNORECASE)
                text = pattern.sub(word.strip(), text)

        # 7. Clean up spacing and capitalize start of sentences
        text = re.sub(r"[ \t]+", " ", text).strip()
        if text:
            text = text[0].upper() + text[1:]
        return text

    # --- STAGE 2: AI POLISH & COMMAND MODE (OLLAMA / GROQ) ---
    def apply_ai_brain(self, text, style_hint):
        mode = self.config.get("ai_mode", "Smart Clean (Offline 0ms)")

        # If offline mode and not in Command Mode, return instant rule-cleaned text
        if mode == "Smart Clean (Offline 0ms)" and not self.command_mode_active:
            return text

        self.update_status("✨ AI Polishing...", "#a855f7")

        if self.command_mode_active and self.selected_context_text:
            system_prompt = (
                "You are Wispr Flow Command Mode. Apply the user's spoken instruction to transform "
                "the provided SELECTED TEXT. Output ONLY the final transformed text without quotes or explanations."
            )
            user_prompt = f"SELECTED TEXT:\n{self.selected_context_text}\n\nSPOKEN INSTRUCTION:\n{text}"
        else:
            vocab = ", ".join(self.config.get("dictionary", []))
            system_prompt = (
                "You are Wispr Flow AI, an elite voice-to-text auto-editor. "
                "Clean up the user's dictated speech into ready-to-send writing. "
                "1. Remove filler words, false starts, and self-corrections (keep only the final intended meaning). "
                "2. Fix grammar, punctuation, and capitalization naturally while keeping the user's authentic voice. "
                "3. Format lists cleanly if the user enumerates items. "
                f"4. Context style: {style_hint}. "
                f"5. Custom vocabulary: {vocab}. "
                "Output ONLY the final polished text—never add commentary or quotes."
            )
            user_prompt = text

        try:
            if "Groq" in mode and self.config.get("groq_api_key"):
                return self.call_groq(system_prompt, user_prompt)
            else:
                return self.call_ollama(system_prompt, user_prompt)
        except Exception:
            # Graceful fallback so you never lose a dictation if Ollama/Groq is unreachable
            return text

    def call_ollama(self, system_prompt, user_prompt):
        url = "http://localhost:11434/api/generate"
        payload = json.dumps({
            "model": self.config.get("ollama_model", "llama3.2:3b"),
            "system": system_prompt,
            "prompt": user_prompt,
            "stream": False,
            "options": {"temperature": 0.1}
        }).encode("utf-8")

        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("response", "").strip() or user_prompt

    def call_groq(self, system_prompt, user_prompt):
        url = "https://api.groq.com/openai/v1/chat/completions"
        payload = json.dumps({
            "model": "llama-3.3-70b-versatile",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.1
        }).encode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.get('groq_api_key', '').strip()}",
            "User-Agent": "WisprFlowLocal/1.0"
        }
        req = urllib.request.Request(url, data=payload, headers=headers)
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()

    # --- SETTINGS WINDOW (DICTIONARY, SNIPPETS, AI CONFIG) ---
    def open_settings(self):
        win = tk.Toplevel(self.root)
        win.title("Wispr Flow Pro Settings")
        win.geometry("420x430")
        win.configure(bg="#1e1e1e")
        win.attributes("-topmost", True)

        tk.Label(
            win, text="Personal Dictionary (comma-separated):",
            font=("Segoe UI", 9, "bold"), fg="#ffffff", bg="#1e1e1e"
        ).pack(anchor="w", padx=15, pady=(12, 2))

        dict_entry = tk.Entry(win, font=("Segoe UI", 9), bg="#2d2d2d", fg="#ffffff", insertbackground="white")
        dict_entry.pack(fill=tk.X, padx=15, pady=2)
        dict_entry.insert(0, ", ".join(self.config.get("dictionary", [])))

        tk.Label(
            win, text="Voice Snippets (one per line as  trigger : replacement):",
            font=("Segoe UI", 9, "bold"), fg="#ffffff", bg="#1e1e1e"
        ).pack(anchor="w", padx=15, pady=(10, 2))

        snip_text = tk.Text(win, height=6, font=("Consolas", 9), bg="#2d2d2d", fg="#ffffff", insertbackground="white")
        snip_text.pack(fill=tk.X, padx=15, pady=2)
        for k, v in self.config.get("snippets", {}).items():
            snip_text.insert(tk.END, f"{k} : {v.replace(chr(10), '\\n')}\n")

        tk.Label(
            win, text="Local Ollama Model Name (for Local AI Mode):",
            font=("Segoe UI", 9, "bold"), fg="#ffffff", bg="#1e1e1e"
        ).pack(anchor="w", padx=15, pady=(10, 2))

        ollama_entry = tk.Entry(win, font=("Segoe UI", 9), bg="#2d2d2d", fg="#ffffff", insertbackground="white")
        ollama_entry.pack(fill=tk.X, padx=15, pady=2)
        ollama_entry.insert(0, self.config.get("ollama_model", "llama3.2:3b"))

        tk.Label(
            win, text="Groq API Key (Optional, free from console.groq.com):",
            font=("Segoe UI", 9, "bold"), fg="#ffffff", bg="#1e1e1e"
        ).pack(anchor="w", padx=15, pady=(10, 2))

        groq_entry = tk.Entry(win, font=("Segoe UI", 9), bg="#2d2d2d", fg="#ffffff", show="*", insertbackground="white")
        groq_entry.pack(fill=tk.X, padx=15, pady=2)
        groq_entry.insert(0, self.config.get("groq_api_key", ""))

        def save_and_close():
            self.config["dictionary"] = [w.strip() for w in dict_entry.get().split(",") if w.strip()]
            new_snips = {}
            for line in snip_text.get("1.0", tk.END).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    new_snips[k.strip().lower()] = v.strip().replace("\\n", "\n")
            self.config["snippets"] = new_snips
            self.config["ollama_model"] = ollama_entry.get().strip() or "llama3.2:3b"
            self.config["groq_api_key"] = groq_entry.get().strip()
            self.save_config()
            win.destroy()

        tk.Button(
            win, text="💾 Save Settings", command=save_and_close,
            font=("Segoe UI", 10, "bold"), bg="#10b981", fg="#ffffff",
            relief="flat", padx=12, pady=6
        ).pack(pady=15)


if __name__ == "__main__":
    root = tk.Tk()
    app = WisprFlowProApp(root)
    root.mainloop()