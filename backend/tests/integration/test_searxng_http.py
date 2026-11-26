from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsConfigDict

from mechanic.application.errors import ExternalServiceError
from mechanic.infrastructure.http.searxng import SearxngPartsSearch
from mechanic.infrastructure.settings import Settings

QUERY = "236-1003014-И3 Головка цилиндров в сборе купить"


class _IsolatedSettings(Settings):
    model_config = SettingsConfigDict(env_file=None, env_prefix="TASK49_TEST_")


@pytest.mark.asyncio
async def test_searxng_search_params_timeout_and_safe_top_five() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/search"
        assert dict(request.url.params) == {
            "q": QUERY,
            "format": "json",
            "language": "ru",
        }
        assert request.extensions["timeout"] == dict.fromkeys(
            ("connect", "read", "write", "pool"), 8.0
        )
        assert request.headers["accept-encoding"] == "identity"
        results = [
            {
                "title": f"Предложение {number}",
                "url": f"https://store.test/{number}",
                "domain": "ignored.test",
                "content": "  Описание товара.  ",
            }
            for number in range(7)
        ]
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "javascript:void(0)"},
                    {"url": "https://store.test@other.test/"},
                    results[0],
                    *results,
                ],
                "unresponsive_engines": [["google", "CAPTCHA"]],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        offers = await SearxngPartsSearch(client, "http://searxng:8080/").search(QUERY)
    assert [item.url for item in offers] == [
        f"https://store.test/{number}" for number in range(5)
    ]
    assert offers[0].model_dump() == {
        "title": "Предложение 0",
        "url": "https://store.test/0",
        "domain": "store.test",
        "snippet": "Описание товара.",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "missing_url",
        "http_error",
        "html",
        "captcha",
        "redirect",
    ],
)
async def test_searxng_unavailable(failure: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ReadTimeout("Истекло время ожидания", request=request)
        if failure == "http_error":
            return httpx.Response(403)
        if failure == "html":
            return httpx.Response(200, text="<html>CAPTCHA</html>")
        if failure == "redirect":
            assert request.url.path == "/search"
            return httpx.Response(302, headers={"Location": "/other"})
        assert failure == "captcha"
        return httpx.Response(
            200,
            json={"results": [], "unresponsive_engines": [["google", "CAPTCHA"]]},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        url = None if failure == "missing_url" else "http://searxng:8080"
        with pytest.raises(ExternalServiceError, match="SearXNG недоступен"):
            await SearxngPartsSearch(client, url).search(QUERY)


@pytest.mark.asyncio
async def test_searxng_empty_results_are_valid() -> None:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [], "unresponsive_engines": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert (
            await SearxngPartsSearch(client, "http://searxng:8080").search(QUERY) == ()
        )


@pytest.mark.asyncio
async def test_searxng_drops_non_public_links_and_limits_offer_fields() -> None:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": f"http://{host}/part"}
                    for host in (
                        "localhost",
                        "sub.localhost.",
                        "store.local",
                        "store.internal",
                        "127.0.0.1",
                        "10.0.0.1",
                        "172.16.0.1",
                        "192.168.0.1",
                        "169.254.169.254",
                        "[::1]",
                        "[fd00::1]",
                        "[::ffff:127.0.0.1]",
                        "2130706433",
                        "0x7f.1",
                        "0177.0.0.1",
                        "%31%32%37.0.0.1",
                    )
                ]
                + [
                    {"url": "https://shop.example/" + "x" * 2048},
                    {
                        "url": "https://shop.example/part",
                        "title": "  " + "Т" * 400,
                        "content": "  " + "О" * 1000,
                    },
                    {"url": "https://8.8.8.8/part"},
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        offers = await SearxngPartsSearch(client, "http://searxng:8080").search(QUERY)
    assert [offer.url for offer in offers] == [
        "https://shop.example/part",
        "https://8.8.8.8/part",
    ]
    assert offers[0].title == "Т" * 200
    assert offers[0].snippet == "О" * 500


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "chunks_read"),
    [
        ({"Content-Length": str(256 * 1024 + 1)}, 0),
        ({"Content-Encoding": "gzip"}, 0),
        ({}, 2),
    ],
)
async def test_searxng_aborts_oversized_stream(
    headers: dict[str, str], chunks_read: int
) -> None:
    class Body(httpx.AsyncByteStream):
        read = 0
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(3):
                self.read += 1
                yield b"x" * (128 * 1024 + 1)

        async def aclose(self) -> None:
            self.closed = True

    body = Body()

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=headers, stream=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ExternalServiceError, match="SearXNG недоступен"):
            await SearxngPartsSearch(client, "http://searxng:8080").search(QUERY)
    assert body.read == chunks_read
    assert body.closed


@pytest.mark.parametrize(
    "url",
    ["file:///tmp/search", "ftp://searxng", "/search", "http://", "https://searxng:bad"],
)
def test_searxng_settings_reject_invalid_urls(url: str) -> None:
    with pytest.raises(ValidationError, match="SEARXNG_URL должен быть адресом HTTP"):
        _IsolatedSettings(searxng_url=url)


def test_searxng_settings_allow_http_and_https() -> None:
    for url in ("http://searxng:8080", "https://search.example/instance"):
        assert _IsolatedSettings(searxng_url=url).searxng_url == url
