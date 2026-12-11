"""W-J5: what the six-lane board is drawn from, for a request: the one place the page (handlers/view.get), the poll and the fragment
(handlers/fresh.board_page) take it from, so the three compute the same version. None with the `lanes` switch off: today's page."""
from typing import Optional

from .. import lanes, pressed, presses, switches, view
from ..web import Request


def lanes_in(request: Request, card: str = "") -> Optional[view.LanesIn]:
    """The lanes' kept read (lanes.kept_of: None while nothing usable is kept, and the board then draws today's sections alone), when it
    was read, the runs as last read, and the card asked for (only looked up among the page's sections, never drawn)."""
    project = request.project
    if not switches.is_on(project, lanes.SWITCH):
        return None
    kept = lanes.kept_of(project)
    row = project.store.load_open()
    runs_row = project.store.load_board_runs()
    runs = pressed.RunsRead.from_json(runs_row.body) if runs_row is not None and runs_row.body else None
    return view.LanesIn(kept=kept, read_at=row.read_at if row is not None else None, runs=runs, card=card,
                        start=switches.is_on(project, presses.START_SWITCH))


def card_feet(request: Request) -> bool:
    """Whether a block of notes and buttons carries its card's part (W-J5: the board is drawn, so the block's press can be shown on its
    card when the block is drawn again): the switch on, outside the bubble's window."""
    return switches.is_on(request.project, lanes.SWITCH) and not request.frame_suffix
