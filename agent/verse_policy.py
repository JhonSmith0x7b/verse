"""Verse skill-writing preferences, frozen with each agent's prompt and tool list."""

from contextlib import contextmanager
from contextvars import ContextVar
from enum import Enum
import logging
from typing import Any, Iterator

from hermes_cli import config
from hermes_constants import hermes_home_key


class SkillWritePolicy(str, Enum):
    AUTOMATIC = "automatic"
    EXPLICIT = "explicit"
    DISABLED = "disabled"


EXPLICIT_GUIDANCE = (
    "Skills are user-managed procedures. Create or modify them only upon explicit user request. "
    "Do not proactively suggest skill creation or maintenance."
)
READ_ONLY_GUIDANCE = "Skills are read-only. Use existing skills without suggesting or attempting changes."
MEMORY_GUIDANCE = (
    "Remember durable facts, preferences, conventions, and established decisions that will help you work "
    "with the user in future sessions. Be selective and concise. Leave temporary details and lengthy "
    "procedures in session history."
)


def configured_policy(settings: dict[str, Any], platform: str | None = None) -> SkillWritePolicy:
    # Curator is separately opted into via curator.consolidate or a manual maintenance run.
    if platform == "curator":
        return SkillWritePolicy.AUTOMATIC
    raw = config.cfg_get(settings, "skills", "write_policy", default="automatic")
    try:
        return SkillWritePolicy(str(raw).strip().lower())
    except ValueError:
        logging.getLogger(__name__).warning("Invalid skills.write_policy. Disabling agent skill writes.")
        return SkillWritePolicy.DISABLED


def get_write_policy(agent: Any) -> SkillWritePolicy:
    policy = getattr(agent, "_skill_write_policy", None)
    return policy if isinstance(policy, SkillWritePolicy) else SkillWritePolicy.AUTOMATIC


def skill_review_interval(agent: Any, settings: dict[str, Any]) -> int:
    if get_write_policy(agent) is not SkillWritePolicy.AUTOMATIC:
        return 0
    try:
        return int(config.cfg_get(settings, "skills", "creation_nudge_interval", default=10))
    except (TypeError, ValueError, OverflowError):
        return 10


_bound_policy: ContextVar[tuple[str, SkillWritePolicy] | None] = ContextVar("skill_write_policy", default=None)


@contextmanager
def bind_write_policy(agent: Any) -> Iterator[None]:
    token = _bound_policy.set((hermes_home_key(), get_write_policy(agent)))
    try:
        yield
    finally:
        _bound_policy.reset(token)


def current_write_policy() -> SkillWritePolicy:
    """Tool calls inherit their agent's setting. Out-of-turn inventories read the owning profile."""
    bound = _bound_policy.get()
    if bound is not None and bound[0] == hermes_home_key():
        return bound[1]
    return configured_policy(config.load_config_readonly())
