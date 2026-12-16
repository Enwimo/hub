"""GET routes of the page served by modules of their own, by the exact path (the query string aside): the big
server file looks them up in one place (Web.handler.do_GET) instead of an `if` each. A handler is (web, request) ->
(code, body). A module new since the last release is imported here at once, not when asked: after a rollback to a
tree without it, the running page still has it (tests/test_mixed_versions)."""
import json

from modules.web import library


def _connect(web, req):   # Settings -> General -> Phone (modules/connect/web.py)
    from modules.connect import web as connectweb
    return 200, json.dumps(connectweb.status(web, req), ensure_ascii=False)


def _instances(web, req):   # Settings -> Main -> Hubs on this computer
    from modules.web import instancesweb
    return 200, json.dumps(instancesweb.status(web), ensure_ascii=False)


def _secrets(web, req):   # Settings -> Secrets: the vault without values (modules/web/secretsweb.py)
    from modules.web import secretsweb
    return 200, json.dumps(secretsweb.status(web, req), ensure_ascii=False)


def _library(web, req):   # the section "Files" and a chat's "Files" panel (modules/web/library.py)
    return library.get(web, req)


GET = {"/api/connect": _connect, "/api/instances": _instances, "/api/secrets": _secrets, "/api/library": _library}
