"""Capture actual HTTP requests without recording a bearer credential."""
from dataclasses import dataclass
import asyncio
import httpx
from openbi.domain.hashing import bytes_hash, canonical_json
from openbi.models.compatible_http import strict_json


@dataclass(frozen=True)
class SentRequest:
    method: str
    path: str
    request_hash: str
    payload: dict
    bearer_present: bool


class GatewaySpy:
    def __init__(self, replies, *, delay=0):
        self.replies, self.delay = list(replies), delay
        self.sent: list[SentRequest] = []
        self.transport = httpx.MockTransport(self.handle)

    def capture(self, method, path, body, authorization):
        payload = strict_json(body)
        self.sent.append(SentRequest(method, path, bytes_hash(canonical_json(payload)), payload,
                                     authorization == 'Bearer synthetic-key'))

    async def handle(self, request):
        self.capture(request.method, request.url.path, await request.aread(), request.headers.get('authorization'))
        if self.delay:
            await asyncio.sleep(self.delay)
        reply = self.replies.pop(0) if self.replies else {'status':503}
        if isinstance(reply, Exception):
            raise reply
        if 'raw' in reply:
            return httpx.Response(reply.get('status', 200), content=reply['raw'], headers=reply.get('headers'))
        return httpx.Response(reply.get('status', 200), json=reply.get('body'), headers=reply.get('headers'))


def completion(content, *, usage=True):
    body = {'choices':[{'message':{'role':'assistant', 'content':content}, 'finish_reason':'stop'}]}
    if usage:
        body['usage'] = {'prompt_tokens':11, 'completion_tokens':7}
    return {'body':body}
