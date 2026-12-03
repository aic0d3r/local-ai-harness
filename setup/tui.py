"""Terminal styling, keypress input, and interactive menus (gum + fallback) for setup/."""
import os, shutil, subprocess, sys, textwrap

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


def fits(options):
    """True when every label fits the terminal: gum cuts a longer one off mid-word instead of wrapping it."""
    w = shutil.get_terminal_size().columns if sys.stdout.isatty() else 200
    return all(len(o) + 2 <= w for o in options)  # +2: gum's cursor prefix


def choose(question, options, yes, esc=None, notes=(), headers=(), start=None):
    """notes: detail lines printed wrapped under the question. A row's detail goes here, not into its label: gum cuts a
    label at the window edge, and a label too wide drops the menu to the numbered list.
    headers: options that only title the rows under them (dim; picking one redraws the menu), never returned.
    start: the row the cursor starts on (a redrawn menu keeps it on the row just changed)."""
    real = [o for o in options if o not in headers]
    if len(real) == 1 or yes:
        return real[0]
    if not sys.stdin.isatty():
        no_terminal(question, real[0])
        return real[0]
    if shutil.which("gum") and fits(options):
        # a long menu gets a search line (gum filter); it has no title rows, so a menu with headers stays gum choose
        search = not headers and len(real) > SEARCH_ROWS
        print(question_text(question, notes))  # also the fallback: labels too wide for gum wrap here instead of being cut off
        print(gum_hint(esc, search))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves the user a blank screen
        # gum shows 10 rows by default and pages the rest behind a bare "••"; every row fits unless the window is short
        h = min(len(options), max(5, shutil.get_terminal_size().lines - 4))
        at = start if start in real else real[0]  # the cursor starts on a row you can pick, not on a title
        while True:
            shown = [paint("2", o) if o in headers else o for o in options]
            sel = at.replace(",", "\\,")  # gum splits --selected on commas: 'restarts, rolls back' matched nothing, the cursor fell to the top
            cmd = ([*GUM_FILTER, f"--height={h + 1}", *real] if search else  # +1: the search line; no --selected, the cursor starts on top
                   [*GUM_CHOOSE, f"--height={h}", *([f"--selected={sel}"] if headers or start else []), *shown])
            r = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
            out = r.stdout.strip()  # gum prints the plain text of a painted row
            if search and not out and r.returncode == 0:  # Enter on a search that matched nothing: say so, ask again
                print(paint("2", f"  nothing matched; all {len(real)} rows again"))
                continue
            if out and out in [t.strip() for t in headers]:  # a title: nothing to pick, the menu stays with the cursor there
                at = shown[[o.strip() for o in options].index(out)]  # --selected matches the row as drawn, paint included
                continue
            break
        if out:  # gum trims the line it prints: map it back to the exact option (labels can start with a space)
            print(paint(orange(), ">") + f" {out}")  # gum clears its menu: keep the answer on screen, as a yes/no does
            return next((o for o in real if o.strip() == out), out)
        if r.returncode == 130:  # Ctrl-C: quit everything, even in a submenu (gum exits 1 for a bare Esc, and for q)
            cancel()
        if r.returncode == 1:  # Esc or q: back one level
            return escape(esc)
    print(question_text(question, notes))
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


def pick_rows(question, rows, esc=None, notes=()):
    """Tick any number of rows (./harness prune): gum choose --no-limit, else the numbered list with the numbers typed. -> the ticked
    rows, in the order listed ([] when nothing was ticked: Enter deletes nothing), or esc. rows[0] is the 'everything' row when
    the caller adds one; this helper does not know."""
    if not sys.stdin.isatty():
        no_terminal(question, "none")
        return []
    if shutil.which("gum") and fits(rows):
        print(question_text(question, notes))
        print(paint("2", f"  \u2191\u2193 move \u00b7 space ticks \u00b7 Enter takes the ticked ones \u00b7 {esc_label(esc)}"))
        h = min(len(rows), max(5, shutil.get_terminal_size().lines - 4))
        r = subprocess.run([*GUM_CHOOSE, "--no-limit", f"--height={h}", *rows], stdout=subprocess.PIPE, text=True)
        out = [l.strip() for l in r.stdout.splitlines() if l.strip()]  # Enter on nothing ticked prints a bare newline
        if out:  # gum trims the lines it prints: map them back to the exact rows (labels can start with a space)
            print("\n".join(paint(orange(), ">") + f" {l}" for l in out))
            return [next((o for o in rows if o.strip() == l), l) for l in out]
        if r.returncode == 1:  # Esc or q: back one level
            return escape(esc)
        if r.returncode == 130:  # Ctrl-C: quit everything
            cancel()
        print(paint("2", "  nothing ticked"))
        return []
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


def ask_yn(question, default=False, notes=()):
    """Every yes/no in the wizard: gum choose Yes/No when installed (same look as choose()), else a plain prompt.
    question: 'Headline? one line of detail'; notes: at most one more short line, as in choose()."""
    if not sys.stdin.isatty():
        no_terminal(question, "yes" if default else "no")
        return default
    if shutil.which("gum"):
        # gum choose, not gum confirm: confirm exits 1 for both "No" and Esc, so Esc could not cancel
        print(question_text(question, notes))  # our headline and detail: gum cuts a --header off, and would put it under them
        print(gum_hint("no" if IN_MENU else None))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves a blank prompt
        r = subprocess.run([*GUM_CHOOSE, "--selected", "Yes" if default else "No", "Yes", "No"],
                           stdout=subprocess.PIPE, text=True)
        out = r.stdout.strip()
        if out in ("Yes", "No"):
            print(out.lower())
            return out == "Yes"
        if r.returncode == 1 and IN_MENU:  # Esc in ./harness config: No, back to the menu like its submenus
            print("no")
            return False
        if r.returncode in (1, 130):  # Esc / Ctrl-C cancel the wizard: a yes/no is not a menu, there is no level above
            cancel()
    print(question_text(question, notes))
    esc = "Esc = no" if IN_MENU else "Esc cancels"
    prompt = ("[Y/n]" if default else "[y/N]") + " " + paint("2", f"(Enter = {'yes' if default else 'no'}, {esc})") + " "
    print(prompt, end="", flush=True)
    while True:
        k = key().lower()
        if k == "\x1b" and IN_MENU:
            print("no")
            return False
        if k == "\x1b":
            cancel()
        if k in ("\r", "\n", "y", "n"):
            a = default if k in ("\r", "\n") else k == "y"
            print("yes" if a else "no")
            return a
        print("\n" + paint("2", f"  y or n, Enter for the default, {esc}") + "\n" + prompt, end="", flush=True)


def notice(msg):
    """Update notices in bold yellow on a terminal, plain when piped (start.sh colours its own copy)."""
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
