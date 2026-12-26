import logging
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("FURMEETS_API_KEY")
API_URL = os.getenv("FURMEETS_API_URL")
logger = logging.getLogger(__name__)

class furmeetsApi:
    def __init__(self):
       headers = {}
       if API_KEY:
           headers["Authorization"] = f"Bearer {API_KEY}"
       else:
           logger.warning("FURMEETS_API_KEY is not set; API requests will be unauthenticated")
       self.client = httpx.AsyncClient(
           base_url=API_URL,
           timeout=15.0,
           headers=headers,
       )

    async def getEvents(self, external_id):
        response = await self.client.get("/events", params={"external_id": external_id})
        response.raise_for_status()
        return response.json()

    async def createEvent(self, external_id, description, event_start, event_end):
        response = await self.client.post(
            "/events",
            json={
                "source": "telegram",
                "external_id": str(external_id),
                "description": description,
                "event_start": event_start,
                "event_end": event_end,
            },
        )
        response.raise_for_status()
        return response.json()

    async def getRecentEvents(self, external_id):
        response = await self.client.get(
            "/events/recent", params={"external_id": str(external_id)}
        )
        response.raise_for_status()
        return response.json()

    async def getEventClashes(self, date, exclude_id=None):
        params = {"date": date}
        if exclude_id is not None:
            params["exclude_id"] = exclude_id
        response = await self.client.get("/events/clash", params=params)
        response.raise_for_status()
        return response.json()

    async def modifyEvent(self, event_id, external_id, description, event_start, event_end):
        response = await self.client.put(
            f"/events/{event_id}",
            json={
                "source": "telegram",
                "external_id": str(external_id),
                "description": description,
                "event_start": event_start,
                "event_end": event_end,
            },
        )
        response.raise_for_status()
        return response.json()

    async def deleteEvent(self, event_id, external_id):
        response = await self.client.request(
            "DELETE",
            f"/events/{event_id}",
            json={"source": "telegram", "external_id": str(external_id)},
        )
        response.raise_for_status()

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
