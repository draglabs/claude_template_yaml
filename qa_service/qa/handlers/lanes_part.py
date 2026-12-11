"""W-J5: what the six-lane board is drawn from, for a request: the one place the page (handlers/view.get), the poll and the fragment
(handlers/fresh.board_page) take it from, so the three compute the same version."""
from .. import lanes, phases, pressed, view
from ..web import Request


def lanes_in(request: Request, card: str = "") -> view.LanesIn:
    """The lanes' kept read (lanes.kept_of: None while nothing usable is kept, and the board then draws today's sections alone), when it
    was read, the runs as last read, and the card asked for (only looked up among the page's sections, never drawn); W-J19: the Archive's
    kept closed list, which the Complete lane is drawn from."""
    project = request.project
    kept = lanes.kept_of(project)
    row = project.store.load_open()
    runs_row = project.store.load_board_runs()
    runs = pressed.RunsRead.from_json(runs_row.body) if runs_row is not None and runs_row.body else None
    return view.LanesIn(kept=kept, read_at=row.read_at if row is not None else None, runs=runs, card=card,
                        asked=project.store.team_reads() if card else {},        # W-J12: only an open card's panel draws what is kept
                        phase=request.query.get(phases.PARAM, ""), cut_from=project.store.load_cut_from(),
                        closed=project.store.load_archive())
