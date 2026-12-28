"""
BoxBeacon-Setup.exe - the installer someone downloads and double-clicks.

    BoxBeacon-Setup.exe                     a window: Install, or Update, or Remove
    BoxBeacon-Setup.exe /quiet              the same with no window, for updates and for IT
    BoxBeacon-Setup.exe /quiet /folder=D:\\Apps /data=E:\\Data
                                            the first time, somewhere other than usual: the program in
                                            D:\\Apps\\Box Beacon, the settings and history in E:\\Data\\Box Beacon data
    BoxBeacon-Setup.exe /remove             a window to remove it. Settings → Apps opens this one
    BoxBeacon-Setup.exe /remove /quiet      with no window. Add /everything to take the
                                            settings and the history as well

With /quiet it ends with 0 if all went well and 1 if not. What it did is in setup.log, next to
the program, or in %TEMP%\\BoxBeacon-Setup.log if it stopped before it began.

What uses it: people, Settings → Apps, and program.py when it updates Box Beacon.
What it needs: steps.py, which does the work, and program.zip, which build.py packs inside it.
"""

from __future__ import annotations

import json
import queue
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from app import __version__
from installer.install import Stop
from installer.windows import steps
from installer.windows.places import PROGRAM_NAME, YOURS_NAME, Places, ours_in, version_in

INSIDE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent / "build"))  # where build.py's things are, inside the finished file or before
PICTURES = INSIDE / "pictures"
PROGRAM = INSIDE / "program.zip"

NAVY, GOLD, GOLD_LIT, PURPLE, PURPLE_END = "#0E1A2B", "#F5B400", "#FFC933", "#26103F", "#4A2C70"
WHITE, GREY, LINE, GREEN, RED = "#FFFFFF", "#5B6675", "#DCE6F2", "#0A7D1B", "#B3261E"
WIDE, HIGH, BAND = 620, 500, 92  # the window, and the purple band along the top


def wanted(words: list[str], now: Places) -> Places:
    """Where /folder= and /data= ask for it to go."""
    program, yours = now.program, now.yours
    for word in words:
        name, _, folder = word.partition("=")
        folder = folder.strip('" ')  # Windows leaves one behind after "D:\\Apps\\"
        if folder and name.lower().lstrip("-/") == "folder":
            program = ours_in(Path(folder), PROGRAM_NAME)
        elif folder and name.lower().lstrip("-/") == "data":
            yours = ours_in(Path(folder), YOURS_NAME)
    return Places(program, yours)


def log_file(places: Places, started: bool = True) -> Path:
    """setup.log, next to the program. In the Temp folder if nothing was put in place, because then that folder isn't ours."""
    ours = places.program.is_dir() and (started or places.in_use())
    return places.program / "setup.log" if ours else Path(tempfile.gettempdir()) / "BoxBeacon-Setup.log"


def write_log(file: Path, text: str) -> None:
    """Add to the log. If that can't be done, installing matters more."""
    try:
        with file.open("a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
    except OSError:
        pass


def do(work, places: Places) -> tuple[object, str]:
    """Do some work, and turn anything that goes wrong into words. Returns (what came of it, the words), and one of them is empty."""
    try:
        return work(), ""
    except Stop as why:
        file, words = log_file(places, started=not isinstance(why, steps.NotStarted)), str(why)
    except Exception as problem:
        file = log_file(places)
        write_log(file, traceback.format_exc())
        words = f"Something went wrong: {steps.in_words(problem)}. {steps.HELP}\n{file}"
    write_log(file, f"Stopped: {words}")
    return None, words


def installing(windows, places: Places, tell):
    """The work of installing, with each step written down as it starts."""
    def told(number: int) -> None:
        """One more step."""
        write_log(log_file(places, started=number > 1), f"{__version__}: {number} of {len(steps.STEPS)}  {steps.STEPS[number - 1]}")
        tell(number)

    ready = steps.install(windows, places, PROGRAM, __version__, told, setup=Path(sys.executable))
    write_log(log_file(places), f"Box Beacon {ready.version} is running, in {places.program} and {places.yours}.")
    return ready


def quietly(windows, places: Places, removing: bool, everything: bool) -> int:
    """No window. Returns 0 if all went well."""
    if removing:
        words = do(lambda: steps.remove(windows, places, everything), places)[1]
        return 1 if words else 0
    ready, words = do(lambda: installing(windows, places, lambda number: None), places)
    if not places.in_use():
        return 1
    try:
        places.result.write_text(json.dumps({"ok": bool(ready), "words": words or f"Box Beacon {ready.version} is running."}), encoding="utf-8")
    except OSError:
        pass
    return 0 if ready else 1


# ------------------------------------------------------------------ the window
class Window:
    """The installer's window. It shows one page at a time: what it will do, how it's going, and how it ended."""

    def __init__(self, windows, places: Places, removing: bool = False) -> None:
        """Draw the band along the top, then the first page."""
        import tkinter as tk
        from tkinter import font

        self.tk, self.windows, self.places = tk, windows, places
        self.root = root = tk.Tk()
        self.size = max(1.0, root.winfo_fpixels("1i") / 96)  # 1.5 on a screen where Windows makes everything 150%
        self.face = "Chakra Petch" if "Chakra Petch" in font.families(root) else "Segoe UI"
        root.title("Box Beacon")
        root.configure(bg=WHITE)
        root.resizable(False, False)
        left, top = (root.winfo_screenwidth() - self.px(WIDE)) // 2, (root.winfo_screenheight() - self.px(HIGH)) // 3
        root.geometry(f"{self.px(WIDE)}x{self.px(HIGH)}+{left}+{max(0, top)}")
        self.draw_band()
        self.foot = tk.Frame(root, bg=WHITE)  # for the buttons. It gets its room before the page does, so a long page can't squash them
        self.foot.pack(side="bottom", fill="x", padx=self.px(32), pady=(self.px(8), self.px(22)))
        self.page = tk.Frame(root, bg=WHITE)
        self.page.pack(fill="both", expand=True, padx=self.px(32), pady=(self.px(22), 0))
        self.busy, self.news = False, queue.Queue()
        root.protocol("WM_DELETE_WINDOW", self.close)
        before = version_in(places.in_use())
        self.show_remove() if removing and before else self.show_start(before)

    def px(self, length: float) -> int:
        """A length on this screen."""
        return round(length * self.size)

    def close(self) -> None:
        """The cross in the corner. Not halfway through, because half an installation helps nobody."""
        if not self.busy:
            self.root.destroy()

    # -------------------------------------------------------------- what pages are made of
    def draw_band(self) -> None:
        """The purple band with the logo and the name, as on the dashboard."""
        band = self.tk.Canvas(self.root, height=self.px(BAND), bg=PURPLE, highlightthickness=0)
        band.pack(fill="x")
        start, end = ([int(colour[i:i + 2], 16) for i in (1, 3, 5)] for colour in (PURPLE, PURPLE_END))
        width = self.px(WIDE)
        for x in range(0, width, 2):
            shade = "#" + "".join(f"{round(a + (b - a) * x / width):02x}" for a, b in zip(start, end, strict=True))
            band.create_rectangle(x, 0, x + 2, self.px(BAND), fill=shade, outline="")
        icons = {round(56 * scale): PICTURES / f"logo-{round(56 * scale)}.png" for scale in (1, 1.25, 1.5, 2, 3)}
        best = icons[min(icons, key=lambda size: abs(size - self.px(56)))]
        x = self.px(32)
        if best.exists():
            self.logo = self.tk.PhotoImage(file=str(best))
            band.create_image(x, self.px(BAND) // 2, image=self.logo, anchor="w")
            x += self.px(72)
        band.create_text(x, self.px(BAND) // 2, text="Box Beacon", fill=WHITE, anchor="w", font=(self.face, 22, "bold"))
        band.create_text(width - self.px(32), self.px(BAND) // 2, text=__version__, fill=LINE, anchor="e", font=(self.face, 11))

    def fresh(self, heading: str, colour: str = NAVY) -> None:
        """An empty page with a heading."""
        for old in (*self.page.winfo_children(), *self.foot.winfo_children()):
            old.destroy()
        self.words(heading, 17, colour, bold=True)

    def words(self, text: str, size: int = 11, colour: str = GREY, bold: bool = False, gap: int = 6):
        """Some words on the page."""
        label = self.tk.Label(self.page, text=text, fg=colour, bg=WHITE, justify="left", anchor="w", wraplength=self.px(WIDE - 72),
                              font=(self.face, size, "bold" if bold else "normal"))
        label.pack(fill="x", pady=(0, self.px(gap)))
        return label

    def buttons(self, *pairs) -> None:
        """A row of buttons along the bottom, the main one last and in gold. Enter presses the main one."""
        for place, (text, action) in enumerate(reversed(pairs)):
            main = place == 0
            button = self.tk.Button(self.foot, text=text, command=action, relief="flat", bd=0, cursor="hand2", fg=NAVY, activeforeground=NAVY,
                                    bg=GOLD if main else LINE, activebackground=GOLD_LIT if main else "#C9D6E6",
                                    padx=self.px(22), pady=self.px(8), font=(self.face, 11, "bold"))
            button.pack(side="right", padx=(self.px(10), 0))
            if main:
                button.focus_set()
                button.bind("<Return>", lambda _, press=action: press())  # this one's, and not whichever the loop ends on

    # -------------------------------------------------------------- the pages
    def show_start(self, before: str) -> None:
        """What it's about to do."""
        if not before:
            self.fresh("Watch your whole network from this PC")
            self.words("Box Beacon finds the computers, switches, printers and everything else on your network, and tells you when something needs you.")
            self.words("It runs quietly on this PC, starts with Windows and keeps itself up to date. "
                       "The best place for it is a PC that's always on, because it can't watch while the PC is off or asleep.")
            self.words("It takes about two minutes, and asks you nothing.", colour=NAVY)
            self.words(f"The program goes in {self.places.program}, and your settings and history in {self.places.yours}.", 10)
            self.buttons(("Choose where", self.show_where), ("Cancel", self.close), ("Install", self.install))
        elif before == __version__:
            self.fresh(f"Box Beacon {before} is on this PC")
            self.words("If something isn't right, this puts the program in place again. Your settings and history stay as they are.")
            self.buttons(("Remove", self.show_remove), ("Close", self.close), ("Put it right", self.install))
        elif steps.version_tuple(before) > steps.version_tuple(__version__):
            self.fresh("This PC has a newer Box Beacon")
            self.words(f"It has {before}, and this installer has {__version__}, so there's nothing to do.")
            self.buttons(("Remove", self.show_remove), ("Close", self.close))
        else:
            self.fresh(f"Update Box Beacon to {__version__}")
            self.words(f"This PC has {before}. Your settings and history stay as they are, and if the new version doesn't start, {before} is put back.")
            self.buttons(("Remove", self.show_remove), ("Cancel", self.close), ("Update", self.install))

    def show_where(self, problem: str = "") -> None:
        """Choose the folders, for a PC with a small C: or one where programs live somewhere else."""
        self.fresh("Choose where it goes")
        kept = self.windows.places_now().env.exists()  # the settings and history of last time stay where they are
        self.show_folder("The program", "About 100 MB for each version, and there are two during an update.", "program", PROGRAM_NAME)
        self.show_folder("Your settings and history", "They're here from last time, so they stay here." if kept else
                         "This is the part that grows. Settings has a limit for it, which is 30 GB to begin with.", "yours", "" if kept else YOURS_NAME)
        if problem:
            self.words(f"✕  {problem}", 10, RED)
        self.buttons(("Back", lambda: self.show_start("")), ("Install", self.install))

    def show_folder(self, name: str, about: str, which: str, ours: str) -> None:
        """One of the two folders, with a button to change it. `ours` is the name our own folder gets in the one they choose, or "" if it can't change."""
        row = self.tk.Frame(self.page, bg=WHITE)
        row.pack(fill="x", pady=(self.px(4), self.px(10)))
        if ours:
            self.tk.Button(row, text="Change", command=lambda: self.choose(which, ours), relief="flat", bd=0, cursor="hand2", fg=NAVY, bg=LINE, activebackground="#C9D6E6",
                           padx=self.px(14), pady=self.px(5), font=(self.face, 10, "bold")).pack(side="right", anchor="n", padx=(self.px(12), 0))
        folder = getattr(self.places, which)
        for text, size, colour, weight in ((name, 12, NAVY, "bold"), (str(folder), 11, NAVY, "normal"),
                                           (f"{steps.free_room(folder) / 1024 ** 3:,.0f} GB free. {about}", 10, GREY, "normal")):
            self.tk.Label(row, text=text, fg=colour, bg=WHITE, justify="left", anchor="w", wraplength=self.px(WIDE - (170 if ours else 72)),
                          font=(self.face, size, weight)).pack(fill="x")

    def choose(self, which: str, ours: str) -> None:
        """Open Windows' own window for choosing a folder, and only keep one that Box Beacon can use."""
        from tkinter import filedialog

        picked = filedialog.askdirectory(parent=self.root, title="Choose a folder", mustexist=False)
        if not picked:
            return
        before, folder = self.places, ours_in(Path(picked), ours)
        self.places = Places(folder, before.yours) if which == "program" else Places(before.program, folder)
        try:
            steps.check_where(self.windows, self.places)
        except Stop as why:
            self.places = before
            self.show_where(str(why))
        else:
            self.show_where()

    def install(self) -> None:
        """Show the steps, and do them."""
        self.fresh("Installing Box Beacon")
        self.lines = []
        for name in steps.STEPS:
            self.lines.append((self.words(f"○   {name}", 12, GREY, gap=8), name))
        self.note = self.words("You can carry on with something else.", 10, GREY)
        self.start(lambda: installing(self.windows, self.places, lambda number: self.news.put(("step", number))), self.show_done, self.install)

    def show_step(self, number: int) -> None:
        """Tick the steps before this one, and point at this one."""
        for place, (label, name) in enumerate(self.lines, 1):
            mark, colour = ("✓", GREEN) if place < number else ("●", NAVY) if place == number else ("○", GREY)
            label.configure(text=f"{mark}   {name}", fg=colour)
        if number == 4:
            self.note.configure(text="The first start can take a minute or two, while Windows looks through the new files.")

    def show_done(self, ready) -> None:
        """How to get in."""
        self.fresh("✓  Box Beacon is running", GREEN)
        table = self.tk.Frame(self.page, bg=WHITE)
        table.pack(fill="x", pady=(0, self.px(8)))
        for row, (name, value) in enumerate((("On this PC", ready.here), ("Anywhere else", ready.elsewhere), ("Name", ready.name), ("Password", ready.password))):
            self.tk.Label(table, text=name, fg=GREY, bg=WHITE, font=(self.face, 11), anchor="w").grid(row=row, column=0, sticky="w", pady=self.px(3))
            box = self.tk.Entry(table, relief="flat", bd=0, highlightthickness=0, readonlybackground=WHITE, fg=NAVY, font=(self.face, 12, "bold"), width=34)
            box.insert(0, value)
            box.configure(state="readonly")  # so it can be selected and copied, but not changed
            box.grid(row=row, column=1, sticky="w", padx=(self.px(18), 0))
        self.words("Keep that password somewhere safe. Next, press New devices on the dashboard, and Box Beacon goes looking.")
        for note in ready.notes:
            self.words(f"⚠  {note}", 10, NAVY)
        copy = f"Box Beacon\nAddress: {ready.elsewhere}\nName: {ready.name}\nPassword: {ready.password}\n"
        self.buttons(("Copy", lambda: (self.root.clipboard_clear(), self.root.clipboard_append(copy))), ("Close", self.close),
                     ("Open Box Beacon", lambda: (self.windows.open_page(ready.here), self.close())))

    def show_remove(self) -> None:
        """Ask what to do with the settings and history before removing it."""
        self.fresh("Remove Box Beacon from this PC?")
        self.words("It stops watching your network straight away. Any agents on your other computers stay there until you remove them.")
        keep = self.tk.BooleanVar(self.root, True)
        for value, text in ((True, "Keep my settings and history, in case I put it back"), (False, "Delete my settings and history as well. This can't be undone")):
            self.tk.Radiobutton(self.page, text=text, variable=keep, value=value, bg=WHITE, activebackground=WHITE, fg=NAVY, selectcolor=WHITE,
                                anchor="w", highlightthickness=0, font=(self.face, 11)).pack(fill="x", pady=self.px(3))
        self.buttons(("Remove", lambda: self.remove(not keep.get())), ("Keep Box Beacon", self.close))

    def remove(self, everything: bool) -> None:
        """Take it away."""
        self.fresh("Removing Box Beacon")
        self.words("This takes a few seconds.")
        self.start(lambda: steps.remove(self.windows, self.places, everything) or True,
                   lambda _: self.show_removed(everything), lambda: self.remove(everything))

    def show_removed(self, everything: bool) -> None:
        """It's gone."""
        self.fresh("✓  Box Beacon has been removed", GREEN)
        self.words("Your settings and history are gone too." if everything else f"Your settings and history are still in {self.places.yours}. Install it again and it carries on from there.")
        self.buttons(("Close", self.close))

    def show_failed(self, words: str, again) -> None:
        """What went wrong, in words that can be copied."""
        self.fresh("✕  That didn't work", RED)
        box = self.tk.Text(self.page, height=8, wrap="word", relief="flat", bd=0, bg=WHITE, fg=NAVY, font=(self.face, 11), highlightthickness=0)
        box.insert("1.0", words)
        box.configure(state="disabled")
        box.pack(fill="x")
        self.buttons(("Close", self.close), ("Try again", again))

    # -------------------------------------------------------------- the work
    def start(self, work, then, again) -> None:
        """Do the work beside the window, which would freeze otherwise."""
        self.busy = True
        threading.Thread(target=lambda: self.news.put(("end", do(work, self.places))), daemon=True).start()
        self.listen(then, again)

    def listen(self, then, again) -> None:
        """Show whatever has happened since last time."""
        while not self.news.empty():
            kind, what = self.news.get()
            if kind == "step":
                self.show_step(what)
                continue
            self.busy = False
            result, words = what
            if words:
                self.show_failed(words, again)
            else:
                then(result)
            return
        self.root.after(100, lambda: self.listen(then, again))


def main() -> int:
    """Do what was asked for, with a window or without."""
    import ctypes

    from installer.windows import windows

    asked = {word.lower().lstrip("-/") for word in sys.argv[1:]}
    places = windows.places() if "remove" in asked else wanted(sys.argv[1:], windows.places())
    if "quiet" in asked:
        return quietly(windows.Windows(), places, "remove" in asked, "everything" in asked)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # or Windows stretches the window, and the words are blurred
    for weight in (400, 700):  # our typeface, for this window only
        ctypes.windll.gdi32.AddFontResourceExW(str(PICTURES / f"chakra-petch-{weight}.ttf"), 0x10, 0)
    window = Window(windows.Windows(), places, "remove" in asked)
    if (PICTURES / "boxbeacon.ico").exists():
        window.root.iconbitmap(str(PICTURES / "boxbeacon.ico"))
    window.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
