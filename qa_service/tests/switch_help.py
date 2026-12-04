"""Test support for feature switches: declare one for a test, and run a check with a switch off and on.

The shipped list (`qa.switches.SWITCHES`) is never edited by a test. `declared` puts a switch on the list for the length
of a `with` block and takes it off again, whatever happens inside; `none_declared` empties the list the same way.
`each_state` runs a check twice, switch off then on, as a subTest each, and leaves the switch as it found it:

    with switch_help.declared("board-chat"):
        def check(on):
            ...                       # a request, then what it should show with the switch `on` or off
        switch_help.each_state(self, project, "board-chat", check)
"""
from contextlib import contextmanager

from qa import switches


@contextmanager
def declared(name, sentence="A made-up feature, for a test.", item="W-TEST", added="2026-12-03"):
    """The switch `name` is on the list inside the block, and only there."""
    if any(one.name == name for one in switches.SWITCHES):
        raise AssertionError("the switch %s is already declared" % name)
    saved = switches.SWITCHES
    one = switches.Switch(name, sentence, item, added)
    switches.check((one,) + tuple(saved))
    switches.SWITCHES = tuple(saved) + (one,)
    try:
        yield one
    finally:
        switches.SWITCHES = saved


@contextmanager
def none_declared():
    """The list is empty inside the block, whatever the shipped list holds."""
    saved = switches.SWITCHES
    switches.SWITCHES = ()
    try:
        yield
    finally:
        switches.SWITCHES = saved


def each_state(test, project, name, check):
    """Calls check(False) with the project's switch off, then check(True) with it on, each inside a subTest.
    Afterwards the switch is as it was."""
    before = switches.is_on(project, name)
    try:
        for state in (False, True):
            project.store.set_switch(name, state)
            with test.subTest(switch=name, on=state):
                check(state)
    finally:
        project.store.set_switch(name, before)
