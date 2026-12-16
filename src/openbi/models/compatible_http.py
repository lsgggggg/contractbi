"""One bounded Chat Completions subset. No redirects, environment proxies or retries."""
import asyncio
from dataclasses import dataclass
import json
import ssl
import httpx
from openbi.domain.contracts import ProviderSetting
from openbi.domain.protocols import CancellationToken
from openbi.application.cancellation import Cancelled
from openbi.storage.errors import StateError


@dataclass(frozen=True)
class Completion:
    content: str
    input_tokens: int | None
    output_tokens: int | None


def strict_json(raw: bytes | str):
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError('duplicate key')
            obj[key] = value
        return obj
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))


class CompatibleHTTP:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None,
                 verify: ssl.SSLContext | bool = True):
        # Injection is a trusted Python dependency, never an HTTP/config test switch.
        self.transport, self.verify = transport, verify

    @staticmethod
    def payload(provider: ProviderSetting, messages: list[dict[str, str]], max_tokens: int) -> dict:
        payload = {'model': provider.model, 'messages': messages, 'stream': False}
        if provider.base_url.rstrip('/').lower() == 'https://api.openai.com/v1':
            return {**payload, 'max_completion_tokens': max_tokens}
        return {**payload, 'temperature': 0, 'max_tokens': max_tokens}

    async def complete(self, provider: ProviderSetting, credential: str, payload: dict,
                       timeout: float, cancellation: CancellationToken) -> Completion:
        if timeout <= 0:
            raise StateError('model_timeout')
        if cancellation.is_cancelled():
            raise Cancelled()
        endpoint = provider.base_url.rstrip('/') + '/chat/completions'
        max_tokens = payload.get('max_completion_tokens') or payload['max_tokens']
        async with httpx.AsyncClient(transport=self.transport, verify=self.verify,
                trust_env=False, follow_redirects=False, timeout=timeout) as client:
            async def send():
                async with client.stream('POST', endpoint, json=payload,
                        headers={'Authorization': 'Bearer ' + credential,
                                 'Content-Type': 'application/json'}) as response:
                    if response.status_code != 200:
                        raise StateError('model_unavailable')
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > min(2097152, max_tokens * 64 + 65536):
                            raise StateError('invalid_model_output')
                    return bytes(data)

            async def cancelled():
                while not cancellation.is_cancelled():
                    await asyncio.sleep(0.02)

            request_task = asyncio.create_task(send())
            cancel_task = asyncio.create_task(cancelled())
            try:
                done, _ = await asyncio.wait({request_task, cancel_task}, timeout=timeout,
                                            return_when=asyncio.FIRST_COMPLETED)
                if cancel_task in done:
                    raise Cancelled()
                if request_task not in done:
                    raise StateError('model_timeout')
                raw = await request_task
            except httpx.TimeoutException:
                raise StateError('model_timeout') from None
            except httpx.HTTPError:
                raise StateError('model_unavailable') from None
            finally:
                for task in (request_task, cancel_task):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(request_task, cancel_task, return_exceptions=True)
        try:
            body = strict_json(raw)
            choices = body['choices']
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError()
            choice = choices[0]
            if choice.get('finish_reason') not in ('stop', None):
                raise ValueError()
            message = choice['message']
            if message.get('role') != 'assistant' or type(message['content']) is not str:
                raise ValueError()
            usage = body.get('usage')
            incoming = usage.get('prompt_tokens') if isinstance(usage, dict) else None
            outgoing = usage.get('completion_tokens') if isinstance(usage, dict) else None
            if not all(type(v) is int and 0 <= v <= 9007199254740991 for v in (incoming, outgoing)):
                incoming = outgoing = None
            return Completion(message['content'], incoming, outgoing)
        except (KeyError, TypeError, ValueError, UnicodeError):
            raise StateError('invalid_model_output') from None
