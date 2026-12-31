import re
from http import HTTPStatus

from curl_cffi.requests import AsyncSession, RequestsError

from app.services.http import HttpRequestError, HttpService


async def fetch_liveball_html(url: str) -> bytes:
    try:
        async with AsyncSession(headers=HttpService.headers, timeout=15) as session:
            response = await session.get(url)
            if response.status_code == HTTPStatus.ACCEPTED:
                response = await session.get(
                    url, cookies=_liveball_cookies(response.content)
                )
    except RequestsError as exc:
        raise HttpRequestError() from exc

    if response.status_code != HTTPStatus.OK:
        raise HttpRequestError(
            "Unexpected Liveball response", status=response.status_code
        )
    return response.content


def _liveball_cookies(html: bytes) -> dict[str, str]:
    # The landing page sets lb_pass in JavaScript and reloads once.
    token = re.search(rb'"lb_pass=",\s*\w+\s*=\s*"([\w.-]+)"', html)
    if token is None:
        raise HttpRequestError("Missing Liveball cookie")
    return {"lb_pass": token[1].decode()}
