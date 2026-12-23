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

    async def createEvent(self, organisation_id, external_id, description, event_start, event_end):
        response = await self.client.post(
            "/events",
            json={
                "source": "telegram",
                "external_id": str(external_id),
                "organisation_id": organisation_id,
                "description": description,
                "event_start": event_start,
                "event_end": event_end,
            },
        )
        response.raise_for_status()
        return response.json()

    async def getEventById(self, event_id):
            response = await self.client.get(f"/events/{event_id}")
            response.raise_for_status()
            return response.json()

    async def associate(self, code, external_id):
        response = await self.client.post(
            "/organisation-channels/redeem",
            params={
                "code": code,
                "platform": "telegram",
                "external_id": external_id,
            },
        )
        response.raise_for_status()
        return response.json()

    async def close(self):
        await self.client.aclose()
