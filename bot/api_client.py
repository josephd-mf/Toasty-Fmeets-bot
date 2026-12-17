import httpx
import os

from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("TELEGRAM_BOT_TOKEN")
API_URL = os.getenv("FURMEETS_API_URL")

class furmeetsApi:
    def __init__(self):
       self.client = httpx.AsyncClient(
           base_url=API_URL,
           timeout=15.0
       )

    async def getEvents(self):
        response = await self.client.get("/events")
        response.raise_for_status()
        return response.json()

    async def close(self):
        await self.client.aclose()
