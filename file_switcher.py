import os
import sys
import tkinter as tk
import pygame

AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".m4a")


class AudioSwitcherApp:
    def __init__(self, root, directory="."):
        self.root = root
        self.root.title("Audio File Switcher")
        self.root.geometry("500x160")

        pygame.mixer.init()

        self.files = sorted(
            os.path.join(directory, name)
            for name in os.listdir(directory)
            if name.lower().endswith(AUDIO_EXTENSIONS)
        )
        self.index = 0
        self.paused = False

        self.label = tk.Label(root, text="", font=("Arial", 12, "bold"), wraplength=460, pady=20)
        self.label.pack()

        self.status = tk.Label(root, text="← Previous  |  Space: Pause/Resume  |  → Next", font=("Arial", 10))
        self.status.pack()

        self.root.bind("<Left>", self.prev_track)
        self.root.bind("<Right>", self.next_track)
        self.root.bind("<space>", self.toggle_pause)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.play_current()

    def play_current(self):
        if not self.files:
            self.label.config(text="No audio files found in this folder.")
            return

        filepath = self.files[self.index]
        filename = os.path.basename(filepath)
        self.label.config(text=f"[{self.index + 1}/{len(self.files)}] Playing:\n{filename}")
        self.paused = False

        try:
            pygame.mixer.music.load(filepath)
            pygame.mixer.music.play()
        except pygame.error as e:
            self.label.config(text=f"Error playing {filename}:\n{e}")

    def next_track(self, event=None):
        if self.files:
            self.index = (self.index + 1) % len(self.files)
            self.play_current()

    def prev_track(self, event=None):
        if self.files:
            self.index = (self.index - 1) % len(self.files)
            self.play_current()

    def toggle_pause(self, event=None):
        if not self.files:
            return
        if self.paused:
            pygame.mixer.music.unpause()
            self.paused = False
        else:
            pygame.mixer.music.pause()
            self.paused = True

    def on_close(self):
        pygame.mixer.quit()
        self.root.destroy()


if __name__ == "__main__":
    target_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    root = tk.Tk()
    app = AudioSwitcherApp(root, target_dir)
    root.mainloop()
