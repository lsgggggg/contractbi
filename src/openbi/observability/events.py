"""Continuous SSE reads committed storage history under the current authorization barrier."""
import asyncio
from openbi.domain.state_machine import TERMINAL_STATES
from openbi.domain.hashing import canonical_json
from openbi.storage.errors import StateError


def cursor(value: str | None) -> int:
    if value is None:
        return 0
    if not value.isascii() or not value.isdecimal() or len(value) > 16:
        raise StateError('invalid_contract')
    result = int(value)
    if result > 9007199254740991:
        raise StateError('invalid_contract')
    return result


async def event_stream(service, context, job_id: str, after: int = 0, *, disconnected=None,
                       poll_seconds: float = 0.1):
    last = after
    quiet = 0
    while True:
        if disconnected is not None and await disconnected():
            return
        try:
            # Both authorization and serialization happen while storage's read/write lock is held.
            with service.db.lock:
                snapshot, events = service.events(context, job_id, last)
                frames = [(e.seq, b'id: ' + str(e.seq).encode() + b'\nevent: task\ndata: ' +
                           canonical_json(e.model_dump(mode='json')) + b'\n\n') for e in events]
        except StateError:
            return
        for seq, frame in frames:
            # Revocation may happen between yields. Recheck before every emitted frame.
            try:
                with service.db.lock:
                    service.get(context, job_id)
            except StateError:
                return
            last = seq
            yield frame
        if snapshot.state in TERMINAL_STATES:
            return
        quiet = 0 if frames else quiet + 1
        if quiet >= max(1, int(10 / poll_seconds)):
            try:
                with service.db.lock:
                    service.get(context, job_id)
            except StateError:
                return
            # A transport comment carries no uncommitted TaskEvent.
            yield b': keepalive\n\n'
            quiet = 0
        await asyncio.sleep(poll_seconds)
