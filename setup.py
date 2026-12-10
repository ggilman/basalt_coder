#!/usr/bin/env python3
"""setup.py - the Basalt Coder setup menu text and option builders.

All menu text (questions, option labels, hints) lives in this file; the shared
prompt machinery is in localcode_lib.cli, which loads this module by path.
The console menu is the supported interface for now; the GUI menu follows.
"""

import os
import sys

import bc_data

HERE = os.path.dirname(os.path.abspath(__file__))
CLI_PATH = os.path.join(HERE, "basalt-coder.py")

# the GUI child process (when the GUI lands) signals through this env var
CHILD_ENV = "BASALT_SETUP_GUI_CHILD"

# ----------------------------------------------------------------------------------------------------
# Menu text shared by the console and (later) GUI menus
# ----------------------------------------------------------------------------------------------------

QUESTIONS = {
    "variant": "Variant",
    "dataDir": "Model folder",
    "context": "Context",
    "kv": "KV cache",
    "port": "Server port",
    "isolation": "OpenCode isolation - keep OpenCode away from the internet?",
    "engineIsolation": "Engine isolation - put OpenCode and the Basalt server on an internal network?",
    "startOpencode": "Start OpenCode?",
    "alias": "Add the bcode shortcut to %s?",
}

STEP_TEXT = ("Asking for setup parameters (arrow keys or digits move, Enter picks, "
             "* default is pre-selected)")

TEXT_HINT = " Enter keeps the default, or type the number or the name"
PICK_HINT = " up/down move, Enter picks, digits jump, Esc keeps the default"
PICKED_FMT = " picked %s"
KEEP_DEFAULT = " keeping the default"

PICK_INPUT = "  pick 1-%d (Enter keeps %s): "
YESNO_INPUT = "  y or n (Enter keeps %s): "
PATH_INPUT = " type a new path, or press Enter to keep the default: "
PORT_INPUT = " type a port, or press Enter to keep the default: "


def trained_context_text(tokens):
    try:
        tokens = int(tokens)
    except (ValueError, TypeError):
        tokens = 0

    if tokens >= 1048576 and tokens % 1048576 == 0:
        return "%dM" % (tokens // 1048576)
    return "%dK" % (tokens // 1024)


def context_label(tokens, trained=None):
    try:
        tokens = int(tokens)
    except (ValueError, TypeError):
        tokens = 0

    if tokens <= 0:
        return "0 (Basalt default, 8192)"

    label = "%dk (%d tokens)" % (tokens // 1024, tokens)

    if trained:
        try:
            trained = int(trained)
        except (ValueError, TypeError):
            trained = None
        if trained and tokens > trained:
            label += " (past trained, YaRN)"

    return label


def context_options(trained=None):
    """The context ladder, capped at the model's trained context (Basalt
    rope-extends past it with YaRN, which costs memory and quality)."""
    import bc_data

    options = []
    for tokens, _label in bc_data.CONTEXT_CHOICES:
        if tokens > 0 and trained and tokens > int(trained):
            continue
        options.append({"value": tokens,
                        "name": "0" if tokens <= 0 else "%dk" % (tokens // 1024),
                        "label": context_label(tokens, trained)})

    return options


def kv_options(adapter, variant=None):
    """The KV choices of the selected variant's family (Basalt's per-model set,
    first entry is the model's default)."""
    if adapter is None:
        return []
    return [{"value": value, "name": value, "label": label}
            for value, label in adapter.kv_choices(variant or {})]


GRADE_LETTERS = {"green": "+", "yellow": "!", "red": "x"}

FASTEST_ICON = "\u26a1"
PRESENT_ICON = "\U0001f4c4"
QUALITY_STARS = {"best": "\u2605\u2605\u2605", "great+": "\u2605\u2605",
                 "great": "\u2605\u2605", "good": "\u2605"}


def quality_stars(variant, star="\u2605"):
    return QUALITY_STARS.get(variant.get("quality_word"), "").replace("\u2605", star)


def variant_label(variant, grade="", fastest=False, star="\u2605",
                  fastest_icon=FASTEST_ICON, present=False, present_icon=PRESENT_ICON):
    """The one-line label of a variant: the title, its download size, the
    quality stars, and the markers the CLI computed (fastest-fitting, already
    on this PC)."""
    prefix = present_icon if present else ""
    mark = ""
    if fastest:
        mark = fastest_icon + " "

    stars = quality_stars(variant, star)
    size = ""
    try:
        size = " (%.0f GB)" % float(variant.get("download_gb") or 0)
    except (TypeError, ValueError):
        pass

    speed = ""
    if variant.get("speed_tok_s"):
        speed = ", ~%d tok/s" % int(variant["speed_tok_s"])

    return "%s%s %s%s%s" % (prefix, mark, variant.get("title", variant.get("model", "")),
                            size + speed, (" " + stars) if stars else "")


def grade_legend(star="\u2605", fastest_icon=FASTEST_ICON, present_icon=PRESENT_ICON):
    return [
        "grades:  + runs at full speed on this PC   ! runs but pays for it   x too little RAM",
        "quality: %s good   %s better   %s best%s fastest this PC can run%s model files already on this PC"
        % (star, star + star, star + star + star, fastest_icon, present_icon),
    ]


def short_name(variant):
    """the variant's name without its trailing parenthetical."""
    return variant.get("title", variant.get("model", "")).rsplit(" (", 1)[0]


# the isolation rows the GUI's two radio columns are built from: "local" is a
# policy for OpenCode alone (the engine always runs in its container anyway),
# "wsl" is Windows-only. Keep the values in sync with
# localcode_lib.util.ISOLATION_CHOICES / ENGINE_ISOLATION_CHOICES.
ISOLATION_GUI_ROWS = (
    {"value": "none", "gui": "None", "allow_engine": True},
    {"value": "local", "gui": "Local Only", "allow_engine": False},
    {"value": "docker", "gui": "Docker", "allow_engine": True},
    {"value": "podman", "gui": "Podman", "allow_engine": True},
    {"value": "wsl", "gui": "WSL Containers", "allow_engine": True, "windows_only": True},
)


def isolation_rows_here():
    """the GUI rows that apply on this OS."""
    return [r for r in ISOLATION_GUI_ROWS
            if not r.get("windows_only") or os.name == "nt"]


def isolation_options():
    return [
        {"value": "none", "name": "none",
         "label": "None - OpenCode runs with normal internet access"},
        {"value": "local", "name": "local",
         "label": "Local Only - OpenCode stays on this PC but nothing it does can leave it"},
        {"value": "docker", "name": "docker",
         "label": "Docker - OpenCode in a container with no internet (needs Docker Desktop)"},
        {"value": "podman", "name": "podman",
         "label": "Podman - the same container wall driven by Podman"},
        {"value": "wsl", "name": "wsl",
         "label": "WSL Containers - the same wall via systemd-nspawn in WSL 2 (Windows only)"},
    ]


def engine_isolation_options():
    return [
        {"value": "none", "name": "none",
         "label": "None - OpenCode reaches the server over this PC's loopback (default)"},
        {"value": "docker", "name": "docker",
         "label": "Docker - OpenCode and the server share an internal network; nothing is published"},
        {"value": "podman", "name": "podman",
         "label": "Podman - the same internal-network wall driven by Podman"},
        {"value": "wsl", "name": "wsl",
         "label": "WSL Containers - the same wall via systemd-nspawn in WSL 2 (Windows only)"},
    ]


# ----------------------------------------------------------------------------------------------------
# GUI info-popup texts
# ----------------------------------------------------------------------------------------------------

def alias_info_text():
    from localcode_lib import brand

    br = brand.get()
    return "\n".join([
        "The %s shortcut" % br.alias,
        "",
        "Adds a command named %s so %s starts from any shell window by just typing %s - no "
        "paths to remember. It runs this same tool, so %s -Status, %s -Stop and %s -Setup "
        "work from anywhere." % (br.alias, br.product.replace("-", " ").title(), br.alias,
                                 br.alias, br.alias, br.alias),
        "",
        "Where the shortcut lands depends on the shell that opened this window:",
        "  PowerShell:  a %s function in your current-user profile file." % br.alias,
        "  cmd:         a DOSKEY macro file in %%USERPROFILE%%\\bin, loaded by a Command "
        "Processor AutoRun entry (any AutoRun value you already have is kept, not replaced).",
        "  bash / zsh:  a marked %s function block in ~/.bashrc, ~/.bash_profile or ~/.zshrc."
        % br.alias,
        "",
        "Pressing the button again just rewrites the block, so it also repairs the shortcut "
        "if this project is ever moved. Close and reopen a shell window before %s works."
        % br.alias,
    ])


def context_info_text(trained=None):
    return "\n".join([
        "Context size",
        "",
        "How much the model can keep in mind at once: the conversation so far, opened files, "
        "tool results. A token is roughly four characters of English, so 32K tokens is a few "
        "hundred pages.",
        "",
        "0 lets Basalt use its default (8,192 tokens) - fine for a quick chat, small for real "
        "coding work. Pick 32K-128K for everyday OpenCode use.",
        "",
        "A bigger context costs two things:",
        "  - RAM/VRAM: the KV cache reserves memory for the whole context and grows in a "
        "straight line with it. The memory summary after setup counts it; if it comes up "
        "tight, lower the context or step the KV cache down.",
        "  - time: a long prompt must first be read before answers start.",
        "",
        ("The selected model was trained on %s tokens. Past that Basalt stretches it with "
         "YaRN: it works, but very long contexts answer weaker." % trained_context_text(trained))
        if trained else "",
    ])


def kv_info_text(adapter, variant=None):
    family = (variant or {}).get("family", "")
    lines = [
        "KV cache quantization",
        "",
        "The KV cache is the memory holding every token the model has already read. This "
        "setting chooses how precisely it is kept: less precision means a smaller cache - "
        "the same context in less RAM/VRAM - at the price of a little answer quality.",
        "",
    ]
    notes = {
        "fp16": "full precision; Basalt's default for the Qwen models.",
        "int8": "about half the memory of fp16; the usual choice for long contexts.",
        "nvfp4": "4-bit after rotation; about a quarter of fp16's memory.",
        "q4_0": "4-bit; the smallest KV for the Qwen models.",
        "k8v4": "8-bit K, 4-bit V; between int8 and q4_0.",
        "k8v5": "experimental; 45% of fp16's memory.",
        "fp8": "Basalt's default for DeepSeek; the model's reference rounding.",
    }
    for value, label in adapter.kv_choices(variant or {}):
        lines.append("  %s: %s" % (value, notes.get(value, label)))
    lines += [
        "",
        "Rule of thumb: keep the default while memory has room; step down a notch when a "
        "large context no longer fits, before you shrink the context itself.",
    ]
    if family == bc_data.FAMILY_DEEPSEEK41:
        lines.append("")
        lines.append("This model family only offers fp8 and fp16.")
    return "\n".join(lines)


def isolation_info(which):
    texts = {
        "none": "\n".join([
            "Isolation: None",
            "",
            "The selected component runs with the normal access of your user account. "
            "Nothing extra is sandboxed.",
        ]),
        "local": "\n".join([
            "Isolation: Local Only (OpenCode only)",
            "",
            "Applies only to OpenCode (disabled when Start OpenCode is off). OpenCode keeps "
            "running on this PC, but nothing leaves it: its webfetch and websearch tools are "
            "switched off, its bash gets a deny list for network tools, and it runs behind a "
            "dead proxy. Local traffic stays exempt, so OpenCode still reaches the Basalt "
            "server. Everything is undone the moment OpenCode exits.",
            "",
            "This is a policy wall, not a jail: the Docker, Podman, and WSL choices are the "
            "real container jail.",
        ]),
        "docker": "\n".join([
            "Isolation: Docker",
            "",
            "Runs the selected component inside a Docker container instead of directly on "
            "this PC. Containers sit on an internal Docker network with no route to the "
            "internet; only the project folder you open is mounted inside. OpenCode reaches "
            "the Basalt server over the internal network or a local relay.",
            "",
            "Needs Docker Desktop or Docker Engine.",
        ]),
        "podman": "\n".join([
            "Isolation: Podman",
            "",
            "The same container wall as Docker, driven by the Podman engine instead. Pick it "
            "when Podman is already installed or Docker Desktop's licensing is a problem.",
        ]),
        "wsl": "\n".join([
            "Isolation: WSL Containers",
            "",
            "The same container wall, run by systemd-nspawn inside a WSL 2 Linux distro - no "
            "container engine at all. Each container gets no network interfaces whatsoever; "
            "communication happens over Unix socket relays.",
            "",
            "Needs Windows plus WSL 2 with systemd in the distro.",
        ]),
    }
    return texts.get(which, "")


def start_opencode_info_text():
    from localcode_lib import brand

    br = brand.get()
    return "\n".join([
        "Start OpenCode",
        "",
        "On (the default): everything works as usual - OpenCode is checked for, installed, "
        "and opened when you run %s, using the isolation modes selected above." % br.alias,
        "",
        "Off: setup never checks for or installs OpenCode, and OpenCode's isolation options "
        "are disabled because OpenCode does not run. When you run %s, the server starts in "
        "its container, and instead of opening OpenCode the run ends with a small window "
        "that says %s is running: the terminal is free the moment the window opens, and "
        "clicking Close stops the server, freeing RAM and VRAM." % (br.alias, br.engine_display),
    ])


def variant_info_text(adapter, variant, grade, note, ram_gb, is_best, fastest, peers,
                      present=False):
    lines = [variant.get("title", variant.get("model", "")), ""]

    if grade == "green":
        lines.append("Runs on this PC.")
    elif grade == "yellow":
        lines.append("Runs here, but %s." % note)
    else:
        lines.append("Will NOT run: this PC does not have the RAM it needs.")

    if is_best:
        lines[-1] += "  It is the best this PC can run."

    if variant.get("speed_tok_s"):
        lines.append("")
        lines.append("Answers ~%d tokens per second." % variant["speed_tok_s"])
        if fastest:
            lines.append("This is the fastest variant this PC can run.")
    elif variant.get("budget"):
        lines.append("")
        lines.append("Part of the experts are read from the SSD when RAM runs short; about "
                     "%d GB of RAM keeps more of them in memory."
                     % 80)

    lines.append("")
    lines.append("Quality: %s. More stars answer better but run slower; fewer stars run faster."
                 % variant.get("quality_word", ""))
    lines.append("Pack size: %s GB (%s)."
                 % (variant.get("download_gb"),
                    "already on this PC" if present else "to download"))

    min_ram = variant.get("min_ram_gb")
    if min_ram:
        lines.append("Needs about %d GB of RAM; this PC has %s GB." % (min_ram, ram_gb))

    trained = adapter.trained_context(variant)
    lines.append("Trained context: %d tokens (%s); beyond that Basalt stretches it with "
                 "YaRN and answers get weaker." % (trained, trained_context_text(trained)))

    kv = adapter.kv_choices(variant)
    if kv:
        lines.append("KV cache choices: %s (default %s)."
                     % (", ".join(v for v, _l in kv), kv[0][0]))

    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------------
# GUI child mode: `python setup.py` (or the detached child -Setup spawns) opens
# the window; OK hands the parameters to the installer in a new console window.
# ----------------------------------------------------------------------------------------------------

def _load_entry():
    import importlib.util

    if not os.path.isfile(CLI_PATH):
        raise SystemExit("basalt-coder.py must sit next to this script: %s" % HERE)

    spec = importlib.util.spec_from_file_location("basalt_coder_entry", CLI_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit("could not load %s" % CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise SystemExit("basalt-coder.py could not load (%s)" % exc)
    return module


def _parse_overrides(raw):
    import json

    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def main():
    entry = _load_entry()

    from localcode_lib import setup_ui

    result = setup_ui.run_setup_gui(entry, sys.modules[__name__],
                                    _parse_overrides(os.environ.get(CHILD_ENV)))
    if result is not None:
        setup_ui.apply_setup(entry, result)


if __name__ == "__main__":
    main()
