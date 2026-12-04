"""The qa-service command: `serve`, and `user` to add or change a user.

The password is read from standard input and never from an argument, and is never printed.
"""
from __future__ import annotations

import argparse
import getpass
import logging
from typing import Callable, Mapping, Optional, Sequence, TextIO

from . import signin
from .config import Settings
from .errors import ConfigError
from .registry import Registry, write_user


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse would quote the offending argument, and one of them could be a password.
        raise ConfigError("usage: qa-service serve | qa-service user <project> <username> "
                          "(the password is read from standard input, never from an argument)")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="qa-service", add_help=True)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub.add_parser("serve", help="run the service")
    user = sub.add_parser("user", help="add a user or change a password; the password comes from standard input")
    user.add_argument("project")
    user.add_argument("username")
    return parser


def _read_password(stdin: TextIO) -> str:
    if stdin.isatty():
        first, again = getpass.getpass("Password: "), getpass.getpass("Again: ")
        if first != again:
            raise ConfigError("the two passwords differ")
        return first
    return stdin.readline().rstrip("\r\n")


# Requests handled at once. A press can hold a thread for 40 seconds, so there are eight. The password hashes, which hold 128 MiB each,
# are bounded apart (signin.HASH_AT_ONCE), so eight threads do not mean eight hashes.
THREADS = 8


def _serve(app, host: str, port: int) -> None:
    from waitress import serve
    serve(app, host=host, port=port, threads=THREADS)


def main(argv: Sequence[str], env: Mapping[str, str], stdin: TextIO, stdout: TextIO, stderr: TextIO,
         serve_fn: Callable = _serve, clock: Optional[Callable[[], float]] = None,
         min_n: int = signin.MIN_SCRYPT_N, services_factory: Callable = None) -> int:
    try:
        try:
            args = _parser().parse_args(list(argv))
        except SystemExit as exit_:
            return int(exit_.code or 0)
        settings = Settings.from_env(env)
        if args.command == "serve":
            import time
            from . import services as services_module
            from .wsgi import App
            logging.basicConfig(level=logging.INFO, stream=stderr, format="%(asctime)s %(name)s %(message)s")
            registry = Registry.load(settings.projects_dir, settings.secrets_dir, settings.data_dir, min_n=min_n)
            services = (services_factory or services_module.real)()
            serve_fn(App(registry, clock or time.time, services, framework_commit=settings.framework_commit),
                     settings.listen_host, settings.listen_port)
            return 0
        username = signin.normalise_username(args.username)
        if username is None:
            raise ConfigError("%r is not a username: use up to 64 letters, digits and . _ @ + -" % args.username)
        password = _read_password(stdin)
        if len(password) < signin.MIN_PASSWORD_LENGTH:
            raise ConfigError("the password must be at least %d characters" % signin.MIN_PASSWORD_LENGTH)
        write_user(settings.projects_dir, settings.secrets_dir, args.project, username,
                   signin.hash_password(password, signin.new_salt()), min_n=min_n)
        stdout.write("Set the password of %s on %s.\n" % (username, args.project))
        return 0
    except ConfigError as exc:
        stderr.write("qa-service: %s\n" % exc)
        return 2
