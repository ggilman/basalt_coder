#!/usr/bin/env python3
"""status.py - the Basalt Coder status dashboard (console for now).

Polls the running server's /health and /status and redraws in place. The GUI
window version follows. Run directly with:

    python status.py [port]
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CLI_PATH = os.path.join(HERE, "basalt-coder.py")

POLL_SECONDS = 2

# the library companion the dashboard borrows its I/O and HTTP helpers from
_COMPANIONS = {}


def _load_companions():
    if "cli" in _COMPANIONS:
        return _COMPANIONS["cli"], _COMPANIONS["server"], _COMPANIONS["console"], _COMPANIONS["util"]

    import importlib.util

    spec = importlib.util.spec_from_file_location("bc_status_cli", CLI_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load %s" % CLI_PATH)
    cli = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cli
    spec.loader.exec_module(cli)

    from localcode_lib import server as server_mod
    from localcode_lib import console
    from localcode_lib import util

    _COMPANIONS.update({"cli": cli, "server": server_mod, "console": console, "util": util})
    return cli, server_mod, console, util


def _http_json(url, timeout=5):
    import json
    import urllib.request

    cli, server_mod, _console, _util = _load_companions()
    request = urllib.request.Request(url)
    for name, value in server_mod.api_key_headers().items():
        request.add_header(name, value)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return None
        return json.loads(raw.decode("utf-8", errors="replace"))


def resolve_port(cli, port):
    """The port to poll: the given one, else a running server's, else the saved."""
    if port:
        return port
    for proc in cli.server_mod.server_processes():
        found = proc.get("port") or cli.server_mod.server_port(proc)
        if found:
            return found
    from localcode_lib import constants

    return cli.util.saved_setup_port(None, constants.DEFAULT_PORT)


def poll_once(port):
    """(lines, ok) for one dashboard tick."""
    _cli, _server, console, _util = _load_companions()
    lines = []
    ok = False

    try:
        health = _http_json("http://127.0.0.1:%d/health" % port)
    except Exception:
        health = None

    if isinstance(health, dict) and health.get("service") == "basalt":
        ok = True
        state = "loading" if health.get("loading") else ("loaded" if health.get("loaded") else "idle")
        lines.append(("model:    %s" % (health.get("model") or "?")))
        lines.append(("state:    %s%s" % (state,
                                          (" (%s%%)" % health["percent"]) if health.get("percent") else "")))
        lines.append(("context:  %s tokens" % (health.get("max_context") or "?")))
        lines.append(("api key:  %s" % ("on" if health.get("api_key") else "off")))
    else:
        lines.append("the %s server did not answer on port %d" % (_brand_name(), port))
        return lines, False

    try:
        status = _http_json("http://127.0.0.1:%d/status" % port)
    except Exception:
        status = None

    if isinstance(status, dict):
        if status.get("busy"):
            phase = status.get("phase") or "working"
            generated = status.get("generated")
            lines.append(("current:  %s%s" % (phase,
                                              (" - %d tokens" % generated) if isinstance(generated, int) else "")))
            timings = status.get("timings") or status.get("last_timings") or {}
            tps = timings.get("predicted_per_second") if isinstance(timings, dict) else None
            if tps:
                lines.append(("speed:    ~%s tok/s" % tps))
        else:
            lines.append("current:  idle")

    return lines, ok


def _brand_name():
    try:
        from localcode_lib import brand
        return brand.get().engine_display
    except Exception:
        return "Basalt"


def _format_bar(fraction, width=30):
    try:
        fraction = max(0.0, min(1.0, float(fraction)))
    except (TypeError, ValueError):
        return ""
    filled = int(round(fraction * width))
    return "#" * filled + "." * (width - filled)


def show_status_panel(port):
    """Console dashboard: refresh in place until Ctrl+C."""
    _cli, _server, console, _util = _load_companions()

    console.write_step("%s status (port %d, refreshing every %ds - Ctrl+C to quit)"
                       % (_brand_name(), port, POLL_SECONDS))
    try:
        while True:
            lines, ok = poll_once(port)
            frame = console.build_box(" %s status" % _brand_name(),
                                      [(line, console.GREEN if ok and line.startswith("model") else None)
                                       for line in lines])
            sys.stdout.write("\033[H\033[J" + "\n".join(frame) + "\n")
            sys.stdout.flush()
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        console.write_step("done")


def run_status(cli_module, port, no_gui):
    """Entry used by basalt-coder.py -Status (and by status.py directly)."""
    show_status_panel(resolve_port(cli_module, port))


if __name__ == "__main__":
    port = 0
    for arg in sys.argv[1:]:
        try:
            port = int(arg)
        except ValueError:
            pass
    cli, _server, _console, _util = _load_companions()
    from localcode_lib import constants

    show_status_panel(port or cli.util.saved_setup_port(None, constants.DEFAULT_PORT))
