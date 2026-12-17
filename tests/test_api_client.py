import unittest
from unittest.mock import patch

import httpx

from bot.api_client import furmeetsApi
from main import post_shutdown


class ApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_events_and_shutdown(self):
        def respond(request):
            self.assertEqual(request.url.path, "/events")
            return httpx.Response(200, json={"data": [{"description": "Meet"}]})

        client = httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()

        self.assertEqual(await api.getEvents(), {"data": [{"description": "Meet"}]})
        with patch("main.api", api):
            await post_shutdown(None)
        self.assertTrue(client.is_closed)
