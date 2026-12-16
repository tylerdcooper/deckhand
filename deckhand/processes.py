# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reap local command helpers even on cancellation or timeout."""
import asyncio


async def finish(proc):
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.communicate()


async def output(proc, timeout=5):
    try:
        return await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        await finish(proc)
        raise
