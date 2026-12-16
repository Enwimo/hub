"""Small read-only GET answers of the page: `PLAIN` maps an exact path to a function (web, handler) -> what goes out
as JSON with 200. The page's server looks a path up here at the place these routes stood in its do_GET (after the
checks of who asks); a route that needs anything more (a status other than 200, headers, a query) stays there.

GET /api/health — whether the page's process still reads the journal (core/tail.py Tail.health) and, where the system
tells it, how many descriptors it holds: what a watchdog of the machine looks at before the process runs out of them.
200 either way: `ok` says it."""
import os


def descriptors():
    """the process's open descriptors, or None where the system does not list them (only Linux has /proc/self/fd)"""
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


def health(web, handler=None):
    reader = web.tail.health()
    out = {"ok": reader["ok"], "journal": reader}
    fds = descriptors()
    if fds is not None:
        out["fds"] = fds
    return out


def signin(web, handler):
    """how the page is signed in to (core/pagepass.py); a signed-out tab hears 401"""
    from core import pagepass
    return {"signin": pagepass.state()}


def instances(web, handler):
    """Settings -> Main -> Hubs on this computer"""
    from modules.web import instancesweb
    return instancesweb.status(web)


def secrets(web, handler):
    """Settings -> Secrets: the vault without values (modules/web/secretsweb.py)"""
    from modules.web import secretsweb
    return secretsweb.status(web, handler)


PLAIN = {"/api/health": health, "/api/signin": signin, "/api/instances": instances, "/api/secrets": secrets}
