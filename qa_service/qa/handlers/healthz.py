from ..web import Request, Response


def get(request: Request) -> Response:
    return Response.json({"ok": True})
