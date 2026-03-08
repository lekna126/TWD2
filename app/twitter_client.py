import asyncio
import aiohttp
from typing import Optional, Dict
from config.settings import TWITTERAPI_IO_KEY

# HTTP status codes that warrant a retry (rate-limited or transient server errors)
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class TwitterClient:
    def __init__(self):
        self.api_key = TWITTERAPI_IO_KEY
        self.base_url = "https://api.twitterapi.io/twitter"
        self.headers = {"X-API-Key": self.api_key}
        self.session = None

    async def __aenter__(self):
        self.session = aiohttp.ClientSession(headers=self.headers)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()

    def _ensure_session(self):
        if not self.session:
            self.session = aiohttp.ClientSession(headers=self.headers)

    async def _get(self, endpoint: str, params: dict,
                   max_attempts: int = 3, base_delay: float = 5.0) -> Optional[dict]:
        """
        GET request with exponential backoff on transient errors (429, 5xx, network).
        Returns parsed JSON dict on success, None on permanent failure.
        """
        self._ensure_session()
        url = f"{self.base_url}/{endpoint}"

        for attempt in range(max_attempts):
            try:
                async with self.session.get(url, params=params) as resp:
                    if resp.status == 200:
                        return await resp.json()

                    body = await resp.text()
                    if resp.status in _RETRYABLE_STATUSES and attempt < max_attempts - 1:
                        wait = base_delay * (2 ** attempt)
                        print(f"  ! HTTP {resp.status} on {endpoint} "
                              f"(attempt {attempt + 1}/{max_attempts}), retrying in {wait:.0f}s")
                        await asyncio.sleep(wait)
                        continue

                    print(f"  ! HTTP {resp.status} on {endpoint}: {body[:200]}")
                    return None

            except aiohttp.ClientError as e:
                if attempt < max_attempts - 1:
                    wait = base_delay * (2 ** attempt)
                    print(f"  ! Network error on {endpoint} "
                          f"(attempt {attempt + 1}/{max_attempts}), retrying in {wait:.0f}s: {e}")
                    await asyncio.sleep(wait)
                else:
                    print(f"  ! Network error on {endpoint} after {max_attempts} attempts: {e}")

        return None

    async def get_user_by_handle(self, username: str) -> Optional[Dict]:
        data = await self._get("user/info", {"userName": username})
        return data.get("data") if data else None

    async def get_user_last_tweets(self, username: str, cursor: str = "") -> Dict:
        """Fetch recent posts FROM a user's timeline. Returns up to 20 per page."""
        params = {"userName": username}
        if cursor:
            params["cursor"] = cursor

        raw = await self._get("user/last_tweets", params)
        if not raw:
            return {"tweets": [], "has_next_page": False}

        inner = raw.get("data") or {}
        tweets = inner.get("tweets", [])
        print(f"    [API] last_tweets @{username}: {len(tweets)} tweets")
        return {
            "tweets": tweets,
            "has_next_page": inner.get("has_next_page", False),
            "next_cursor": inner.get("next_cursor", ""),
        }

    async def get_user_mentions(self, username: str,
                                since_time: Optional[int] = None,
                                cursor: str = "") -> Dict:
        """Fetch tweets that mention/tag a user handle."""
        params = {"userName": username}
        if since_time:
            params["sinceTime"] = since_time
        if cursor:
            params["cursor"] = cursor

        data = await self._get("user/mentions", params)
        if not data:
            return {"tweets": [], "has_next_page": False}

        print(f"    [API] mentions status={data.get('status')} tweets={len(data.get('tweets', []))}")
        return data

    async def get_tweet_replies(self, tweet_id: str, cursor: str = "") -> Dict:
        """Fetch replies to a tweet. Uses v2 endpoint; normalises to 'tweets' key."""
        params = {"tweetId": tweet_id, "queryType": "Latest"}
        if cursor:
            params["cursor"] = cursor

        raw = await self._get("tweet/replies/v2", params)
        if not raw:
            return {"tweets": [], "has_next_page": False}

        inner = raw.get("data") or raw
        replies = inner.get("tweets", [])
        print(f"    [API] replies tweet={tweet_id}: {len(replies)} replies")
        return {
            "tweets": replies,
            "has_next_page": inner.get("has_next_page", False),
            "next_cursor": inner.get("next_cursor", ""),
        }

    async def get_tweet_quotes(self, tweet_id: str, cursor: str = "") -> Dict:
        params = {"tweetId": tweet_id}
        if cursor:
            params["cursor"] = cursor

        data = await self._get("tweet/quote", params)
        return data if data else {"tweets": [], "has_next_page": False}

    async def check_follow_relationship(self, source_username: str,
                                        target_username: str) -> bool:
        data = await self._get(
            "user/check_follow",
            {"sourceUserName": source_username, "targetUserName": target_username}
        )
        return data.get("isFollowing", False) if data else False
