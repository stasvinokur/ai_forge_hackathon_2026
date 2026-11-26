"""Клиент JSON API SearXNG."""

import json
import re
from asyncio import timeout
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx

from mechanic.application.errors import ExternalServiceError
from mechanic.application.records import PartsOffer

_TIMEOUT_S = 8.0
_LIMIT = 5
_MAX_BODY_BYTES = 256 * 1024
_MAX_URL_LENGTH = 2048
_MAX_TITLE_LENGTH = 200
_MAX_SNIPPET_LENGTH = 500
_UNAVAILABLE = "SearXNG недоступен."
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IPV4_NUMBER = re.compile(r"(?:[0-9]+|0x[0-9a-f]*)")
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class SearxngPartsSearch:
    def __init__(self, client: httpx.AsyncClient, base_url: str | None) -> None:
        self._client = client
        self._url = f"{base_url.rstrip('/')}/search" if base_url else None

    async def search(self, query: str) -> tuple[PartsOffer, ...]:
        if self._url is None:
            raise ExternalServiceError(_UNAVAILABLE)
        try:
            async with (
                timeout(_TIMEOUT_S),
                self._client.stream(
                    "GET",
                    self._url,
                    params={"q": query, "format": "json", "language": "ru"},
                    headers={"Accept-Encoding": "identity"},
                    follow_redirects=False,
                    timeout=_TIMEOUT_S,
                ) as response,
            ):
                response.raise_for_status()
                if (
                    response.headers.get("content-encoding", "identity").lower()
                    != "identity"
                    or int(response.headers.get("content-length", "0")) > _MAX_BODY_BYTES
                ):
                    raise ExternalServiceError(_UNAVAILABLE)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > _MAX_BODY_BYTES:
                        raise ExternalServiceError(_UNAVAILABLE)
                    body.extend(chunk)
                data = json.loads(body)
        except httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError, RecursionError:
            raise ExternalServiceError(_UNAVAILABLE) from None

        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ExternalServiceError(_UNAVAILABLE)
        offers: dict[str, PartsOffer] = {}
        for result in results:
            offer = _parse_offer(result)
            if offer is not None:
                offers.setdefault(offer.url, offer)
                if len(offers) == _LIMIT:
                    break
        if not offers and data.get("unresponsive_engines"):
            raise ExternalServiceError(_UNAVAILABLE)
        return tuple(offers.values())


def _parse_offer(result: object) -> PartsOffer | None:
    if not isinstance(result, dict):
        return None
    url = result.get("url")
    if not isinstance(url, str) or len(url) > _MAX_URL_LENGTH or any(
        char.isspace() or ord(char) < 32 or char in "\\\x7f" for char in url
    ):
        return None
    try:
        url.encode("utf-8")
        parsed = urlsplit(url)
        domain = parsed.hostname
        if (
            parsed.scheme not in ("http", "https")
            or not domain
            or "@" in parsed.netloc
            or not _public_host(domain)
        ):
            return None
        # Свойство проверяет, что порт, если указан, допустим.
        if parsed.port == 0:
            return None
    except ValueError:
        return None
    title = result.get("title")
    snippet = result.get("content")
    return PartsOffer(
        title=_text(title, _MAX_TITLE_LENGTH),
        url=url,
        domain=domain,
        snippet=_text(snippet, _MAX_SNIPPET_LENGTH),
    )


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit].encode("utf-8", errors="replace").decode()


def _public_host(host: str) -> bool:
    if "%" in host:
        return False
    name = host.encode("idna").decode("ascii").lower().removesuffix(".")
    try:
        address = ip_address(name)
    except ValueError:
        labels = name.split(".")
        return (
            len(name) <= 253
            and len(labels) >= 2
            and not name.endswith(_LOCAL_SUFFIXES)
            and not _IPV4_NUMBER.fullmatch(labels[-1])
            and all(_DNS_LABEL.fullmatch(label) for label in labels)
        )
    return address.is_global and not address.is_multicast
