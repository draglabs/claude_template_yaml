"""The one Jinja2 environment. Autoescape is on for every template: the pages show text
that agents and people wrote."""
import os

from jinja2 import Environment, FileSystemLoader, StrictUndefined

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

ENVIRONMENT = Environment(
    loader=FileSystemLoader(TEMPLATES),
    autoescape=True,
    undefined=StrictUndefined,   # a name a page uses but is not given is an error, not an empty string
)


def render(name: str, **values) -> str:
    return ENVIRONMENT.get_template(name).render(**values)
