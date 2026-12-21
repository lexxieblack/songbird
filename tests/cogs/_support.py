"""Helpers for exercising py-cord slash commands without a gateway."""

import inspect
from typing import Any

import discord


async def invoke(cog: object, name: str, ctx: discord.ApplicationContext, **kwargs: Any) -> None:
    """Call a command's underlying callback with its owning cog."""
    command = getattr(cog, name)
    callback = command.callback
    for parameter_name, parameter in inspect.signature(callback).parameters.items():
        if parameter_name in {"self", "ctx"} or parameter_name in kwargs:
            continue
        default = parameter.default
        if isinstance(default, discord.Option):
            kwargs[parameter_name] = default.default
    await callback(cog, ctx, **kwargs)
