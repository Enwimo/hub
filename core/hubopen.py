"""`hub open` (bin/hub service_cmd): a hub whose page does not answer is turned on first; then the desktop app's window
of this hub when the app is there (core/desktop.py), else the caller opens the browser or prints the link.

Kept out of bin/hub: the command's own steps, the service itself stays there (it is passed in as turn_on).
"""
import os
import sys
import time

from core import desktop, i18n, instance

UP_WAIT = 60   # s: how long `hub open` waits for a page it has just turned on


def up(state_dir, unit, answers, turn_on, wait=UP_WAIT, sleep=time.sleep):
    """The page answers, or the hub is turned on and waited for up to wait s; the link comes anyway after that (it may
    come up later), but not silently. No OS service — nothing to turn on: the way to start it by hand, and exit."""
    if answers():
        return
    if not unit:
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.exit(i18n.t("cli.service.no_unit", python=sys.executable, path=os.path.join(repo, "bin", "hub-up")))
    turn_on()
    end = time.time() + wait
    while not answers() and time.time() < end:
        sleep(1)
    if not answers():
        print(i18n.t("cli.service.open_not_up", log=os.path.join(state_dir, "logs", "hub-up.log")), file=sys.stderr)


def window(state_dir):
    """The desktop app's window of this hub. True — it came; False — no app here, or it did not come (said so on
    stderr): the browser then."""
    got = desktop.open_app(state_dir, instance.name(state_dir))
    if got == desktop.OPENED:
        print(i18n.t("cli.service.open_app"))
        return True
    if got:   # the app is there but its window did not come
        print(i18n.t("cli.service.open_app_silent" if got == desktop.SILENT else "cli.service.open_app_failed",
                     wait=desktop.WAIT), file=sys.stderr)
    return False
