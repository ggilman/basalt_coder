#!/usr/bin/env python3
"""setup.py - the Basalt Coder setup menu text and option builders.

All menu text (questions, option labels, hints) lives in this file; the shared
prompt machinery is in localcode_lib.cli, which loads this module by path.
The console menu is the supported interface for now; the GUI menu follows.
"""

import os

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
