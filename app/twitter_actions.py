import aiohttp
import asyncio
from typing import Optional

class TwitterActionClient:
    """
    Client for performing Twitter actions (DM, Reply, Quote) using auth_token + ct0.
    Supports proxy configuration per account.
    """
    
    def __init__(self, auth_token: str, ct0: str, proxy: Optional[str] = None):
        self.auth_token = auth_token
        self.ct0 = ct0
        self.proxy = proxy
        self.base_url = "https://api.twitter.com"
        
    def _get_headers(self):
        return {
            "authorization": "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA",
            "cookie": f"auth_token={self.auth_token}; ct0={self.ct0}",
            "x-csrf-token": self.ct0,
            "content-type": "application/json",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
    
    async def check_following(self, source_user_id: str, target_user_id: str) -> bool:
        """Check if source_user follows target_user"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.base_url}/1.1/friendships/show.json"
                params = {
                    "source_id": source_user_id,
                    "target_id": target_user_id
                }
                
                async with session.get(
                    url, 
                    headers=self._get_headers(),
                    params=params,
                    proxy=self.proxy
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return data.get('relationship', {}).get('source', {}).get('following', False)
                    return False
        except Exception as e:
            print(f"Error checking following: {e}")
            return False
    
    async def send_dm(self, recipient_id: str, message: str) -> bool:
        """Send a DM to a user"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.base_url}/1.1/direct_messages/events/new.json"
                payload = {
                    "event": {
                        "type": "message_create",
                        "message_create": {
                            "target": {"recipient_id": recipient_id},
                            "message_data": {"text": message}
                        }
                    }
                }
                
                async with session.post(
                    url,
                    headers=self._get_headers(),
                    json=payload,
                    proxy=self.proxy
                ) as resp:
                    return resp.status in [200, 201]
        except Exception as e:
            print(f"Error sending DM: {e}")
            return False
    
    async def reply_to_tweet(self, tweet_id: str, message: str) -> bool:
        """Reply to a tweet"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.base_url}/2/tweets"
                payload = {
                    "text": message,
                    "reply": {"in_reply_to_tweet_id": tweet_id}
                }
                
                async with session.post(
                    url,
                    headers=self._get_headers(),
                    json=payload,
                    proxy=self.proxy
                ) as resp:
                    return resp.status in [200, 201]
        except Exception as e:
            print(f"Error replying to tweet: {e}")
            return False
    
    async def quote_tweet(self, tweet_id: str, message: str) -> bool:
        """Quote tweet a tweet"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.base_url}/2/tweets"
                payload = {
                    "text": message,
                    "quote_tweet_id": tweet_id
                }
                
                async with session.post(
                    url,
                    headers=self._get_headers(),
                    json=payload,
                    proxy=self.proxy
                ) as resp:
                    return resp.status in [200, 201]
        except Exception as e:
            print(f"Error quote tweeting: {e}")
            return False
