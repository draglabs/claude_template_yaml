"""The service's own refusals. A message names what is wrong and never prints a secret's value."""


class ConfigError(Exception):
    """A setting, a registration, a secrets file or a directory is wrong. The service does not start."""
