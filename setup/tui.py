"""Terminal styling, keypress input, and interactive menus (gum + fallback) for setup/."""
import os, re, shutil, signal, subprocess, sys, textwrap, time

# ---------- ask ----------
def cancel():
    """Ctrl-C at any prompt, or a plain message when nothing else can be done: leave cleanly, no traceback."""
    print("\ncancelled")
    sys.exit(130)


BACK = object()  # Esc in a submenu: return to the menu above instead of quitting everything


def esc_label(esc):
    """What Esc does here, as the prompt says it."""
    if esc is None:
        return "Esc cancels"
    return "Esc = back" if esc is BACK else f"Esc = {esc}"


def key():
    """One keypress without Enter (the no-gum prompts), so Esc works there too."""
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)  # keeps ISIG: Ctrl-C raises KeyboardInterrupt
        data = os.read(fd, 8)  # arrow keys arrive as one read ("\x1b[A"), bare Esc as "\x1b"
        # Ctrl-D (or the terminal went away) and Ctrl-C cancel. Ctrl-C normally arrives as a signal, but not every setup
        # delivers it as one (a pty without a controlling terminal hands it over as a byte): treat both the same.
        if not data or b"\x04" in data or b"\x03" in data:
            cancel()
        return data.decode(errors="ignore")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def head_detail(question):
    """'Ask this? the rest' -> ('Ask this?', 'the rest'). The headline is the question and stays short; the detail explains it.
    gum truncates a header at the terminal width instead of wrapping, so it only ever gets the headline."""
    i = question.find("?")
    if i < 0:
        return question, ""
    return question[:i + 1], question[i + 1:].strip()


def question_text(question, notes=()):
    """The question as printed: the headline bold, the detail dimmed under it, both wrapped. Each note is its own
    dimmed paragraph under the detail."""
    head, detail = head_detail(question)
    w = term_width()
    out = [paint("1", line) for line in textwrap.wrap(head, w)]
    for para in (detail, *notes):
        out += [paint("2", line) for line in textwrap.wrap(para, w, initial_indent="  ", subsequent_indent="    " if para is not detail else "  ")]
    return "\n".join(out)


def term_width():
    """Columns to wrap to: the terminal's, capped at 78 so a maximized window does not give very long lines. Piped output
    is never wrapped."""
    return min(78, max(20, shutil.get_terminal_size().columns - 2)) if sys.stdout.isatty() else 10**6


def no_terminal(question, answer):
    """A question nobody can answer: the default is taken, and the output says so (a log shows what was chosen)."""
    print(paint("2", f"{question} -> {answer} (no terminal: default)"))


def escape(esc):
    """Esc or Ctrl-C in a menu: cancel the wizard, or return esc when the menu says what Esc means (settings: done)."""
    if esc is None:
        cancel()
    print()  # end the prompt line the way Enter does
    return esc


def gum_hint(esc, search=False):
    """gum's own help line says nothing about Esc, so ours replaces it (--no-show-help), above the menu. search: gum filter,
    where the first Esc only clears the typed text."""
    if search:
        return paint("2", f"  type to search \u00b7 \u2191\u2193 move \u00b7 Enter picks \u00b7 {esc_label(esc).replace('Esc', 'Esc twice', 1)}")
    return paint("2", f"  \u2191\u2193 move \u00b7 Enter picks \u00b7 {esc_label(esc)}")


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clip(text, width):
    """Truncate text to visible width with '…', keeping ANSI escapes intact and closed."""
    if len(_ANSI.sub("", text)) <= width:
        return text
    out, vis, styled = [], 0, False
    for tok in re.split(r"(\x1b\[[0-9;]*m)", text):
        if tok.startswith("\x1b["):
            out.append(tok)
            styled = True
        else:
            take = tok[:max(0, width - 1 - vis)]
            out.append(take)
            vis += len(take)
            if vis >= width - 1:
                break
    out.append("\u2026" + ("\033[0m" if styled else ""))
    return "".join(out)


def fits(options):
    """True when every label's visible width fits the terminal."""
    w = shutil.get_terminal_size().columns if sys.stdout.isatty() else 200
    return all(len(_ANSI.sub("", o)) + 2 <= w for o in options)  # +2: gum's cursor prefix


def _choose_tty(question, options, esc, notes, headers, start):
    """Interactive arrow-key menu with truly non-selectable section headers (gum choose lets the cursor land on headers)."""
    header_set = set(headers)
    selectable = [i for i, o in enumerate(options) if o not in header_set]
    pos = selectable.index(options.index(start)) if start in options and start not in header_set else 0
    print("\n" + question_text(question, notes))
    print(gum_hint(esc))
    h = min(len(options), max(5, shutil.get_terminal_size().lines - 6))
    top, drawn = 0, 0
    old_tty, fd = None, None
    try:
        import termios, tty
        fd = sys.stdin.fileno()
        old_tty = termios.tcgetattr(fd)
        tty.setcbreak(fd)
    except Exception:
        old_tty = None

    def style_sel(text):
        if os.environ.get("NO_COLOR"):
            return f"> {text}"
        oc = orange()
        return f"\033[{oc}m> " + text.replace("\033[0m", f"\033[0m\033[{oc}m") + "\033[0m"

    def render():
        nonlocal drawn, top
        cur = selectable[pos]
        want_top = cur - 1 if cur > 0 and options[cur - 1] in header_set else cur
        if want_top < top:
            top = want_top
        elif cur >= top + h:
            top = cur - h + 1
        top = max(0, min(top, len(options) - h))
        w = max(10, shutil.get_terminal_size().columns - 2)
        lines = []
        for i in range(top, top + h):
            o = options[i]
            if o in header_set:
                lines.append("  " + paint("2", _clip(o, w)))
            elif i == cur:
                lines.append(style_sel(_clip(o, w)))
            else:
                lines.append("  " + _clip(o, w))
        if len(options) > h:
            lines.append(paint("2", f"  {top + 1}-{top + h} of {len(options)}"))
        sys.stdout.write((f"\x1b[{drawn}A" if drawn else "") + "".join(f"\r\x1b[K{l}\n" for l in lines))
        sys.stdout.flush()
        drawn = len(lines)

    def clear():
        nonlocal drawn
        if drawn:
            sys.stdout.write(f"\x1b[{drawn}A\r\x1b[J")
            sys.stdout.flush()
            drawn = 0

    def read_keys():
        if old_tty is None:
            return key()
        data = os.read(fd, 64)
        if not data or b"\x04" in data or b"\x03" in data:
            clear()
            cancel()
        return data.decode(errors="ignore")

    sys.stdout.write("\x1b[?25l")
    try:
        render()
        while True:
            k = read_keys()
            while k:
                if k.startswith("\x1b["):
                    j = next((i + 1 for i in range(2, len(k)) if "@" <= k[i] <= "~"), len(k))
                    tok, k = k[:j], k[j:]
                elif k.startswith("\x1bO") and len(k) >= 3:
                    tok, k = k[:3], k[3:]
                else:
                    tok, k = k[0], k[1:]
                if tok in ("\x1b[A", "\x1bOA", "k"):
                    pos = max(0, pos - 1)
                elif tok in ("\x1b[B", "\x1bOB", "j"):
                    pos = min(len(selectable) - 1, pos + 1)
                elif tok in ("\x1b[H", "\x1bOH", "\x1b[1~", "g"):
                    pos = 0
                elif tok in ("\x1b[F", "\x1bOF", "\x1b[4~", "G"):
                    pos = len(selectable) - 1
                elif tok == "\x1b[5~":
                    pos = max(0, pos - h)
                elif tok == "\x1b[6~":
                    pos = min(len(selectable) - 1, pos + h)
                elif tok in ("\r", "\n"):
                    clear()
                    picked = options[selectable[pos]]
                    print(paint(orange(), ">") + f" {_ANSI.sub('', picked).strip()}")
                    return picked
                elif tok in ("\x1b", "q"):
                    clear()
                    return escape(esc)
            render()
    except KeyboardInterrupt:
        clear()
        cancel()
    finally:
        if old_tty is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()


def choose(question, options, yes, esc=None, notes=(), headers=(), start=None):
    """notes: detail lines printed wrapped under the question. A row's detail goes here, not into its label: wide labels clip
    with '…' in gum rather than dropping to the numbered list.
    headers: options that only title the rows under them (dim, skipped by arrow keys), never returned.
    start: the row the cursor starts on (a redrawn menu keeps it on the row just changed)."""
    real = [o for o in options if o not in headers]
    if len(real) == 1 or yes:
        return real[0]
    if not sys.stdin.isatty():
        no_terminal(question, real[0])
        return real[0]
    if headers and sys.stdout.isatty():
        return _choose_tty(question, options, esc, notes, headers, start)
    if shutil.which("gum"):
        # uniform arrow-key navigation across all menus: single Esc = back, real section headers, cursor memory
        print("\n" + question_text(question, notes))
        print(gum_hint(esc))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves the user a blank screen
        # gum shows 10 rows by default and pages the rest behind a bare "••"; every row fits unless the window is short
        h = min(len(options), max(5, shutil.get_terminal_size().lines - 4))
        w = max(10, shutil.get_terminal_size().columns - 2) if sys.stdout.isatty() else 200
        disp_of = {o: _clip(paint("2", o) if o in headers else o, w) for o in options}
        plain_to_orig = {_ANSI.sub("", disp_of[o]).strip(): o for o in real}
        header_plains = {_ANSI.sub("", disp_of[o]).strip(): disp_of[o] for o in headers}
        shown = [disp_of[o] for o in options]
        at = disp_of[start if start in real else real[0]]  # the cursor starts on a row you can pick, not on a title
        while True:
            sel = at.replace(",", "\\,")  # gum splits --selected on commas: 'restarts, rolls back' matched nothing, the cursor fell to the top
            cmd = [*GUM_CHOOSE, f"--height={h}", *([f"--selected={sel}"] if headers or start else []), *shown]
            r = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
            out = r.stdout.strip()  # gum prints the plain text of a painted row
            if out and out in header_plains:  # a title: nothing to pick, the menu stays with the cursor there
                at = header_plains[out]  # --selected matches the row as drawn, paint included
                continue
            break
        if out:  # gum trims and strips ANSI from the line it prints: map it back to the exact option
            print(paint(orange(), ">") + f" {out}")  # gum clears its menu: keep the answer on screen, as a yes/no does
            return plain_to_orig.get(out, out)
        if r.returncode == 130:  # Ctrl-C: quit everything, even in a submenu (gum exits 1 for a bare Esc, and for q)
            cancel()
        if r.returncode == 1:  # Esc or q: back one level
            return escape(esc)
    print("\n" + question_text(question, notes))
    i = 0
    for o in options:
        if o in headers:
            print(paint("2", f"  {o}"))
            continue
        i += 1
        print("\n".join(textwrap.wrap(f"{i}) {o}", term_width(), initial_indent="  ", subsequent_indent="     ")))
    options = real
    back = esc_label(esc)
    if len(options) <= 9:  # one keypress picks
        prompt = f"pick 1-{len(options)} " + paint("2", f"(Enter = 1, {back})") + ": "
        print(prompt, end="", flush=True)
        while True:
            k = key()
            if k in ("\x1b", "q"):  # q too, as gum takes it
                return escape(esc)
            if k in ("\r", "\n") or (k.isdigit() and 0 < int(k) <= len(options)):
                i = int(k) if k.isdigit() else 1
                print(i)
                return options[i - 1]
            # other keys used to vanish silently: say what works, then ask again
            print("\n" + paint("2", f"  type 1-{len(options)}, Enter for 1, or {back.lower()}") + "\n" + prompt, end="", flush=True)
    # more than 9: a whole line, so 10 or 12 can be typed. A typo asks again; it used to pick option 1 silently.
    back2 = back.replace("Esc", "Esc + Enter", 1)  # a line prompt: Esc needs Enter too
    prompt = f"pick 1-{len(options)} " + paint("2", f"(Enter = 1, {back2})") + ": "
    while True:
        a = input(prompt).strip()
        if "\x1b" in a:
            return escape(esc)
        if not a:
            return options[0]
        if a.isdigit() and 0 < int(a) <= len(options):
            return options[int(a) - 1]
        print(paint("2", f"  type 1-{len(options)}, Enter for 1, or {back2}"))


def pick_rows(question, rows, esc=None, notes=(), sizes=None, free=None, fmt=None):
    """Tick any number of rows (./harness prune): interactive checkbox list on a terminal (wide rows clip with '…' instead of
    dropping to numbered input). -> the ticked rows, in the order listed ([] when nothing was ticked: Enter deletes nothing), or esc.
    rows[0] is the 'everything' row when the caller adds one; this helper does not know. sizes (bytes per row) + free (bytes on
    disk) add a live line: ticked count, their total, and free now -> free after."""
    if not rows:
        return []
    if not sys.stdin.isatty():
        no_terminal(question, "none")
        return []
    # gum 2.0.x broke Space in `gum choose --no-limit` (Bubble Tea v2 space key change), so draw the checkboxes ourselves
    if sys.stdout.isatty():
        print(question_text(question, notes))
        print(paint("2", f"  \u2191\u2193 move \u00b7 space ticks \u00b7 Enter takes the ticked ones \u00b7 {esc_label(esc)}"))
        h = min(len(rows), max(5, shutil.get_terminal_size().lines - 6))
        cur, top, ticked, drawn = 0, 0, set(), 0
        old_tty, fd = None, None
        try:
            import termios, tty
            fd = sys.stdin.fileno()
            old_tty = termios.tcgetattr(fd)
            tty.setcbreak(fd)
        except Exception:
            old_tty = None

        def render():
            nonlocal drawn, top
            top = cur if cur < top else max(top, cur - h + 1)
            w = max(10, shutil.get_terminal_size().columns - 4)
            lines = []
            for i in range(top, top + h):
                if i in ticked:
                    mark = paint(orange(), f"\u2713 {_clip(_ANSI.sub('', rows[i]), w)}")
                else:
                    row = _clip(rows[i], w)
                    mark = paint(orange(), "\u2022 ") + row if i == cur else f"\u2022 {row}"
                lines.append((paint(orange(), "> ") if i == cur else "  ") + mark)
            if len(rows) > h:
                lines.append(paint("2", f"  {top + 1}-{top + h} of {len(rows)}"))
            if sizes:
                f = fmt or (lambda b: f"{b / 1e9:.1f} GB")
                tot = sum(sizes[i] for i in ticked)
                summary = f"  {len(ticked)} ticked \u00b7 {f(tot)}" + (f" \u00b7 free {f(free)} \u2192 {f(free + tot)}" if free is not None else "")
                lines.append(paint("1", summary))
            sys.stdout.write((f"\x1b[{drawn}A" if drawn else "") + "".join(f"\r\x1b[K{l}\n" for l in lines))
            sys.stdout.flush()
            drawn = len(lines)

        def clear():
            nonlocal drawn
            if drawn:
                sys.stdout.write(f"\x1b[{drawn}A\r\x1b[J")
                sys.stdout.flush()
                drawn = 0

        def read_keys():
            if old_tty is None:
                return key()
            data = os.read(fd, 64)
            if not data or b"\x04" in data or b"\x03" in data:
                cancel()
            return data.decode(errors="ignore")

        sys.stdout.write("\x1b[?25l")
        try:
            render()
            while True:
                k = read_keys()
                while k:
                    if k.startswith("\x1b["):
                        j = next((i + 1 for i in range(2, len(k)) if "@" <= k[i] <= "~"), len(k))
                        tok, k = k[:j], k[j:]
                    elif k.startswith("\x1bO") and len(k) >= 3:
                        tok, k = k[:3], k[3:]
                    else:
                        tok, k = k[0], k[1:]
                    if tok in ("\x1b[A", "\x1bOA", "k"):
                        cur = max(0, cur - 1)
                    elif tok in ("\x1b[B", "\x1bOB", "j"):
                        cur = min(len(rows) - 1, cur + 1)
                    elif tok in (" ", "x", "\t", "\x1b[32u"):
                        ticked.symmetric_difference_update({cur})
                    elif tok in ("\r", "\n"):
                        clear()
                        out = [r for i, r in enumerate(rows) if i in ticked]
                        print("\n".join(paint(orange(), ">") + f" {r.strip()}" for r in out) if out else paint("2", "  nothing ticked"))
                        return out
                    elif tok in ("\x1b", "q"):
                        clear()
                        return escape(esc)
                render()
        finally:
            if old_tty is not None:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)
            sys.stdout.write("\x1b[?25h")
            sys.stdout.flush()
    print(question_text(question, notes))
    for i, o in enumerate(rows):
        print("\n".join(textwrap.wrap(f"{i}) {o}", term_width(), initial_indent="  ", subsequent_indent="     ")))
    back = esc_label(esc).replace("Esc", "Esc + Enter", 1)  # a line prompt: Esc needs Enter too
    prompt = "pick numbers, space-separated " + paint("2", f"(Enter = none, 0 or all = everything, {back})") + ": "
    print(prompt, end="", flush=True)
    while True:
        a = input().strip()
        if "\x1b" in a:
            return escape(esc)
        nums = [t for t in a.replace(",", " ").split()]
        if not nums:
            print(paint("2", "nothing ticked"))
            return []
        if all(t.isdigit() and int(t) < len(rows) or t in ("all", "a") for t in nums):
            return [rows[0] if t in ("all", "a") else rows[int(t)] for t in dict.fromkeys(nums)]
        print("\n" + paint("2", f"  numbers 0-{len(rows) - 1}, all, Enter for none, or {back}") + "\n" + prompt, end="", flush=True)


IN_MENU = False  # ./harness config: Esc at a yes/no answers No (back to the menu) instead of quitting it


def ask_yn(question, default=False, notes=(), no="No"):
    """Every yes/no in the wizard: gum choose Yes/No when installed (same look as choose()), else a plain prompt.
    question: 'Headline? one line of detail'; notes: at most one more short line, as in choose()."""
    no_lbl = no.lower()
    if not sys.stdin.isatty():
        no_terminal(question, "yes" if default else no_lbl)
        return default
    if shutil.which("gum"):
        # gum choose, not gum confirm: confirm exits 1 for both "No" and Esc, so Esc could not cancel
        print("\n" + question_text(question, notes))  # our headline and detail: gum cuts a --header off, and would put it under them
        print(gum_hint(no_lbl if IN_MENU else None))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves a blank prompt
        r = subprocess.run([*GUM_CHOOSE, "--selected", "Yes" if default else no, "Yes", no],
                           stdout=subprocess.PIPE, text=True)
        out = r.stdout.strip()
        if out in ("Yes", no):
            print(paint(orange(), ">") + f" {out.lower()}")
            return out == "Yes"
        if r.returncode == 1 and IN_MENU:  # Esc in ./harness config: No, back to the menu like its submenus
            print(paint(orange(), ">") + f" {no_lbl}")
            return False
        if r.returncode in (1, 130):  # Esc / Ctrl-C cancel the wizard: a yes/no is not a menu, there is no level above
            cancel()
    print("\n" + question_text(question, notes))
    esc = f"Esc = {no_lbl}" if IN_MENU else "Esc cancels"
    prompt = ("[Y/n]" if default else "[y/N]") + " " + paint("2", f"(Enter = {'yes' if default else no_lbl}, {esc})") + " "
    print(prompt, end="", flush=True)
    while True:
        k = key().lower()
        if k == "\x1b" and IN_MENU:
            print(no_lbl)
            return False
        if k == "\x1b":
            cancel()
        if k in ("\r", "\n", "y", "n"):
            a = default if k in ("\r", "\n") else k == "y"
            print("yes" if a else no_lbl)
            return a
        print("\n" + paint("2", f"  y or n, Enter for the default, {esc}") + "\n" + prompt, end="", flush=True)


def notice(msg):
    """Update notices in bold yellow on a terminal, plain when piped (start.sh colours its own copy)."""
    if " · notes: " in msg:
        head, url = msg.split(" · notes: ", 1)
        print(paint("1;33", head) + "\n" + paint("2", f"  notes: {url}"))
        return
    print(paint("1;33", msg))


BRAND = "#ff7a1a"  # docs/brand palette orange; gum maps hex down on 256-colour terminals itself


# every gum menu (choose() and ask_yn()) goes through this, so none falls back to gum's default pink
GUM_CHOOSE = ["gum", "choose", "--no-show-help", "--header", "", f"--cursor.foreground={BRAND}", f"--selected.foreground={BRAND}"]


GUM_FILTER = ["gum", "filter", "--no-show-help", "--header", "", "--placeholder", "type to search", f"--indicator.foreground={BRAND}",
              f"--match.foreground={BRAND}", f"--cursor-text.foreground={BRAND}"]


SEARCH_ROWS = 9  # more rows than this and a menu gets a search line (the numbered fallback needs two digits past 9 too)


def orange():
    """The brand orange as an ANSI code: exact on truecolor terminals, the nearest 256-colour (208) elsewhere."""
    return "38;2;255;122;26" if os.environ.get("COLORTERM") in ("truecolor", "24bit") else "38;5;208"


def paint(code, text):
    """ANSI colour for a terminal only; NO_COLOR (no-color.org) and piped output get plain text."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def badge(tag):
    """Subtle semantic colour for menu tags (recommended=green, current/running=cyan, on disk=dim); orange stays cursor-only."""
    if not tag:
        return ""
    if tag.startswith("recommended"):
        return paint("32", tag)
    if tag in ("current", "running"):
        return paint("36", tag)
    return paint("2", tag)


def tags_str(tags):
    """Join non-empty semantic badges with ', '."""
    return ", ".join(badge(t) for t in tags if t)


def summary_row(label, text, width=None):
    """One labelled row of the wizard summary. With a width it wraps at word boundaries (a list passes its own break points)
    and every continuation keeps the label column; without one (piped output) it stays one line. The label is dimmed after
    wrapping, so the escape codes never count toward the width."""
    lead = f"  {label:<9}"
    units = text if isinstance(text, list) else text.split()
    if width is None:
        return lead + " ".join(units)
    lines, line = [], None
    for u in units:
        if line is None:
            line = lead + u
        elif len(line) + 1 + len(u) > width:
            lines.append(line)
            line = " " * len(lead) + u
        else:
            line += " " + u
    lines = lines + [line or lead]
    lines[0] = "  " + paint("2", f"{label:<9}") + lines[0][len(lead):]
    return "\n".join(lines)


def fmt_elapsed(secs):
    """Short elapsed duration for completed setup steps: '4s', '1m 23s'."""
    s = max(0, int(round(secs)))
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


_SUB_STEP = re.compile(r"^\s*\[\d+/\d+\]\s+")
_PROGRESS_LINE = re.compile(r"^\s*\[(Hugging Face|ModelScope)\]")
_OK_LINE = re.compile(r"^\s*OK:\s+")
_DEEP_INDENT = re.compile(r"^\s{6,}")
_FETCH_PROGRESS = re.compile(r"^\s*\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?\s*[KMGT]?B\s*\(\s*\d+(?:\.\d+)?%\)")
_OSMOS_HAVE = re.compile(r"^\s+have\s+\S+\s+")
_OSMOS_OK = re.compile(r"^(\s+)ok\s{2,}(.+)$")
_OSMOS_FETCH = re.compile(r"^(\s+)fetch\s+\S+\s+\S+/([^/\s]+)(\s+\([^)]+\).*)$")
_OSMOS_FETCHING = re.compile(r"^(\s+)fetching\s+\S+/([^/\s]+)(\s+.*)$")
_OSMOS_REMOVED = re.compile(r"^(\s+)removed\s+\S+/([^/\s:]+)(:.*)$")
_OSMOS_BUF_LEAD = ("have", "ok", "fetch", "fetching", "removed")


def _format_osmos_line(line, indent="  "):
    """Tighten libosmos installer output: green ✓ on indented ok lines, basename-only on long fetch/removed paths."""
    home = os.path.expanduser("~")
    m = _OSMOS_OK.match(line)
    if m:
        body = m.group(2).replace(home + "/", "~/")
        return f"{indent}{m.group(1)}{paint('32', '✓')} {body}"
    m = _OSMOS_FETCH.match(line)
    if m:
        return f"{indent}{m.group(1)}fetch  {m.group(2)}{m.group(3)}"
    m = _OSMOS_FETCHING.match(line)
    if m:
        return f"{indent}{m.group(1)}fetching {m.group(2)}{m.group(3)}"
    m = _OSMOS_REMOVED.match(line)
    if m:
        return f"{indent}{m.group(1)}removed {m.group(2)}{m.group(3)}"
    return None


def format_sub_prefix(text, indent="  "):
    """Indent a child line under a numbered [n/N] setup step and turn nested [k/m] counters into dim bullets."""
    if _SUB_STEP.match(text):
        return indent + paint("2", "·") + " " + _SUB_STEP.sub("", text, count=1)
    if _PROGRESS_LINE.match(text):
        return indent + text.lstrip()
    if _OK_LINE.match(text):
        return indent + paint("32", "✓") + " " + _OK_LINE.sub("", text, count=1)
    if _DEEP_INDENT.match(text):
        return indent + "  " + text.lstrip()
    return indent + text


class StepTracker:
    """Renders numbered [n/N] setup step headers and closes each step with a timed ✓ / ✗ line."""
    def __init__(self, steps):
        self.steps = steps
        self._active = None
        self._t0 = 0.0

    def _close(self, ok=True):
        if self._active is None:
            return
        dt = fmt_elapsed(time.monotonic() - self._t0)
        mark = paint("32", "✓") if ok else paint("31", "✗")
        label = "done" if ok else "failed"
        print(f"  {mark} {paint('2', f'{label} ({dt})')}")
        self._active = None

    def say(self, key):
        for n, (k, s) in enumerate(self.steps, 1):
            if k == key:
                self._close(True)
                tag = f"[{n}/{len(self.steps)}] "
                wrapped = textwrap.fill(s, term_width(), initial_indent=tag, subsequent_indent=" " * len(tag))
                first, sep, rest = wrapped.partition("\n")
                head = paint(orange(), tag.rstrip()) + " " + paint("1", first[len(tag):])
                print("\n" + head + (sep + paint("1", rest) if sep else ""))
                self._active, self._t0 = key, time.monotonic()
                return

    def done(self):
        self._close(True)

    def fail(self):
        self._close(False)


def run_indented(cmd, env=None, indent="  "):
    """Run a child command with its output indented under the current [n/N] step while keeping a live PTY for progress bars.
    Falls back to plain subprocess.run when stdout is not a TTY or pty is unavailable."""
    if not indent or not sys.stdout.isatty():
        return subprocess.run(cmd, env=env).returncode
    try:
        import fcntl, pty, struct, termios
        master, slave = pty.openpty()
    except (ImportError, OSError):
        return subprocess.run(cmd, env=env).returncode
    sz = shutil.get_terminal_size((80, 24))
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", sz.lines, max(40, sz.columns - len(indent)), 0, 0))
    except OSError:
        pass
    proc = subprocess.Popen(cmd, env=env, stdin=sys.stdin, stdout=slave, stderr=slave)
    os.close(slave)
    at_start, buf, progress_open, have_n = True, "", False, 0
    out = sys.stdout

    def close_progress():
        nonlocal progress_open
        if progress_open:
            out.write("\n")
            progress_open = False

    def flush_have():
        nonlocal have_n
        if have_n:
            close_progress()
            word = "file" if have_n == 1 else "files"
            out.write(f"{indent}  {paint('32', '✓')} {paint('2', f'{have_n} {word} already on disk')}\n")
            have_n = 0

    def emit_line_prefix(s):
        nonlocal at_start
        if not s:
            return
        if at_start:
            flush_have()
            close_progress()
            out.write(format_sub_prefix(s, indent))
            at_start = False
        else:
            out.write(s)

    try:
        while True:
            try:
                chunk = os.read(master, 4096)
            except KeyboardInterrupt:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                continue
            except OSError:
                break
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace").replace("\r\n", "\n")
            for part in re.split(r"(\r|\n)", text):
                if part == "\n" and at_start and _FETCH_PROGRESS.match(buf):
                    # Collapse repeated line-per-tick download stats (e.g. libosmos fetch.py) into one live line
                    flush_have()
                    cols = shutil.get_terminal_size((80, 24)).columns
                    line = _clip(f"{indent}  {buf.strip()}", max(20, cols - 1))
                    out.write(("\r\x1b[K" if progress_open else "") + line)
                    progress_open = True
                    buf = ""
                    at_start = True
                elif part == "\n" and at_start and _OSMOS_HAVE.match(buf):
                    have_n += 1
                    buf = ""
                    at_start = True
                elif part in ("\r", "\n"):
                    if buf:
                        pretty = _format_osmos_line(buf, indent) if (part == "\n" and at_start) else None
                        if pretty is not None:
                            flush_have()
                            close_progress()
                            out.write(pretty)
                            at_start = False
                        else:
                            emit_line_prefix(buf)
                        buf = ""
                    else:
                        flush_have()
                        close_progress()
                    out.write(part)
                    at_start = True
                elif part:
                    if at_start:
                        buf += part
                        # Wait for "[k/m] " prefixes (<12 chars), progress-stat lines (<100 chars), or indented osmos installer lines
                        lead = buf.lstrip()
                        osmos_line = buf != lead and len(buf) < 400 and (
                            any(lead.startswith(w + " ") or w.startswith(lead) for w in _OSMOS_BUF_LEAD))
                        if (len(buf) < 12 and (not lead or (lead.startswith("[") and "]" not in buf))) or (lead and lead[0].isdigit() and len(buf) < 100) or osmos_line:
                            continue
                        emit_line_prefix(buf)
                        buf = ""
                    else:
                        out.write(part)
            out.flush()
    finally:
        if buf:
            emit_line_prefix(buf)
        flush_have()
        close_progress()
        out.flush()
        os.close(master)
    return proc.wait()
