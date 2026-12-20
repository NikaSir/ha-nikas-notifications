"""Fixed-target direct HTTPS observation, never a proof of carrier failure."""
from __future__ import annotations

import asyncio
from html.parser import HTMLParser
import aiohttp

from .network_monitor import Reading

TARGET = "https://captive.apple.com/hotspot-detect.html"


class _Title(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.titles = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
            self.titles.append("")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.titles[-1] += data


async def check(session, clock):
    """Report only a completed probe. TLS/content/HTTP ambiguity stays unknown."""
    try:
        async with session.get(TARGET, allow_redirects=False, ssl=True,
                               timeout=aiohttp.ClientTimeout(total=10)) as response:
            if response.status != 200:
                return None, "unexpected_http_status"
            # Limit even compressed or streamed data; no body stored or logged.
            body = bytearray()
            async for chunk in response.content.iter_chunked(4096):
                body.extend(chunk)
                if len(body) > 16384:
                    return None, "oversize_response"
            parser = _Title()
            parser.feed(body.decode("utf-8"))
            if parser.titles != ["Success"] or parser.in_title:
                return None, "unexpected_content"
            return Reading("on", clock()), "expected_response"
    except (aiohttp.ClientSSLError, aiohttp.ServerFingerprintMismatch):
        return None, "tls_validation_failed"
    except (asyncio.TimeoutError, aiohttp.ClientConnectorError, aiohttp.ServerDisconnectedError):
        return Reading("off", clock()), "target_unreachable"
    except (aiohttp.ClientError, UnicodeError, ValueError):
        return None, "probe_unclassified"
