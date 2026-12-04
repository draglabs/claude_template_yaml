"""The command runner: a timeout ends the whole command, and the readers stay bounded."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import helpers  # noqa: F401
from slots import seed as seedmod
from slots.docker_runtime import STDERR_TAIL, _drain, _subprocess_run
from slots.errors import ConfigError

PARENT = r"""
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c",
    "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(60)", sys.argv[1]])
time.sleep(60)
"""


def descriptors():
    return len(os.listdir("/dev/fd"))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class TimeoutTests(unittest.TestCase):
    def test_a_timeout_ends_the_command_and_its_children_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = os.path.join(tmp, "child.pid")
            threads, fds = threading.active_count(), descriptors()
            started = time.time()
            with self.assertRaises(subprocess.TimeoutExpired):
                _subprocess_run([sys.executable, "-c", PARENT, pidfile], os.environ, None, 1, keep_stdout=True)
            self.assertLess(time.time() - started, 4)          # not after 6 s, not after the child's 60
            deadline = time.time() + 5
            while not os.path.exists(pidfile) and time.time() < deadline:
                time.sleep(0.05)
            pid = int(open(pidfile).read())
            for _ in range(60):
                if not alive(pid):
                    break
                time.sleep(0.05)
            self.assertFalse(alive(pid), "the child of the command is still running")
            self.assertEqual(threading.active_count(), threads)  # the readers were joined
            self.assertEqual(descriptors(), fds)                 # the pipes were closed

    def test_a_command_that_ends_normally_leaves_no_thread_or_descriptor(self):
        threads, fds = threading.active_count(), descriptors()
        for keep in (True, False):
            code, out, err = _subprocess_run([sys.executable, "-c", "print('hi')"], os.environ, None, 30, keep)
            self.assertEqual(code, 0)
        self.assertEqual((threading.active_count(), descriptors()), (threads, fds))


LINGER = r"""
import subprocess, sys
subprocess.Popen([sys.executable, "-c",
    "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(60)", sys.argv[1]])
"""   # exits at once, leaving a child that still holds the output pipes


class LingeringHolderTests(unittest.TestCase):
    def test_a_child_that_outlives_its_command_and_holds_the_pipes_is_killed(self):
        from unittest import mock
        from slots import docker_runtime
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(docker_runtime, "JOIN_SECONDS", 0.5):
            pidfile = os.path.join(tmp, "child.pid")
            threads, fds = threading.active_count(), descriptors()
            started = time.time()
            code, _, _ = _subprocess_run([sys.executable, "-c", LINGER, pidfile], os.environ, None, 30, True)
            self.assertEqual(code, 0)
            self.assertLess(time.time() - started, 10)
            deadline = time.time() + 5
            while not os.path.exists(pidfile) and time.time() < deadline:
                time.sleep(0.05)
            pid = int(open(pidfile).read())
            for _ in range(60):
                if not alive(pid):
                    break
                time.sleep(0.05)
            self.assertFalse(alive(pid), "the pipe holder was left running")
            self.assertEqual((threading.active_count(), descriptors()), (threads, fds))


class FakeStream:
    def __init__(self, chunks, sink, seen):
        self.chunks, self.sink, self.seen = chunks, sink, seen
        self.closed = False

    def read(self, n):
        self.seen.append(len(self.sink))
        return self.chunks.pop() if self.chunks else b""

    def close(self):
        self.closed = True


class DrainTests(unittest.TestCase):
    def test_stderr_never_holds_more_than_twice_its_tail(self):
        sink, seen = bytearray(), []
        stream = FakeStream([b"END"] + [b"e" * 65536 for _ in range(2000)], sink, seen)  # ~130 MB, END last
        _drain(stream, STDERR_TAIL, sink, True)
        self.assertLessEqual(max(seen), 2 * STDERR_TAIL + 65536)
        self.assertLessEqual(len(sink), 2 * STDERR_TAIL)
        self.assertTrue(bytes(sink).endswith(b"END"))
        self.assertTrue(stream.closed)

    def test_stdout_that_is_kept_stops_at_its_cap(self):
        sink, seen = bytearray(), []
        _drain(FakeStream([b"o" * 65536 for _ in range(100)], sink, seen), 1000, sink, False)
        self.assertEqual(len(sink), 1000)


class SeedGuardTests(unittest.TestCase):
    """The races: what lstat reported is no longer what is there when the file is opened."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp)

    def fake_regular(self, real):
        import stat
        reported = os.stat(__file__)  # a regular file's stat
        original = os.lstat

        def lstat(path, *a, **k):
            return reported if str(path).endswith("/swap") else original(path, *a, **k)
        return lstat

    def test_a_link_swapped_in_after_the_check_is_not_followed(self):
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        secret = os.path.join(self.tmp, "secret")
        open(secret, "w").write("TOPSECRET")
        os.symlink(secret, os.path.join(src, "swap"))
        from unittest import mock
        with mock.patch.object(seedmod.os, "lstat", self.fake_regular(None)):
            with self.assertRaises(ConfigError):
                seedmod.copy_seed(src, os.path.join(self.tmp, "dst"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "dst", "swap")))

    def test_a_pipe_swapped_in_after_the_check_is_judged_by_what_was_opened(self):
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        os.mkfifo(os.path.join(src, "swap"))
        from unittest import mock
        with mock.patch.object(seedmod.os, "lstat", self.fake_regular(None)):
            with self.assertRaises(ConfigError) as caught:
                seedmod.copy_seed(src, os.path.join(self.tmp, "dst"))
        self.assertIn("not a plain file", str(caught.exception))

    def test_a_destination_that_already_exists_is_never_written_through(self):
        src = os.path.join(self.tmp, "a.sql")
        open(src, "w").write("NEW")
        target = os.path.join(self.tmp, "existing")
        open(target, "w").write("OLD")
        with self.assertRaises(ConfigError):
            seedmod._file(src, target, "a.sql", seedmod._State(10, 100, 5))
        self.assertEqual(open(target).read(), "OLD")
        outside = os.path.join(self.tmp, "outside")
        open(outside, "w").write("OUTSIDE")
        link = os.path.join(self.tmp, "link")
        os.symlink(outside, link)
        with self.assertRaises(ConfigError):
            seedmod._file(src, link, "a.sql", seedmod._State(10, 100, 5))
        self.assertEqual(open(outside).read(), "OUTSIDE")
