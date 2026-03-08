import random
from datetime import datetime, timedelta

class AccountManager:
    """
    Intelligent account rotation with:
    - Random selection
    - Load balancing
    - Rate limit awareness
    """
    
    def __init__(self, db):
        self.db = db
        self.rate_limit_cooldown_minutes = 30

    async def select_account(self):
        """
        Select best account using smart rotation:
        1. Filter out rate-limited accounts
        2. Weight by inverse usage (least-used gets higher weight)
        3. Random selection from weighted pool
        
        Returns: account dict or None
        """
        # Get all accounts with today's usage
        accounts = await self.db.get_account_usage_today()
        
        if not accounts:
            print("! No enabled accounts available")
            return None
        
        # Filter out rate-limited accounts
        now = datetime.now()
        available = []
        
        for acc in accounts:
            if acc['last_rate_limit']:
                # Check if still in cooldown
                rate_limit_time = datetime.fromisoformat(acc['last_rate_limit'])
                if now - rate_limit_time < timedelta(minutes=self.rate_limit_cooldown_minutes):
                    print(f"⏳ Account {acc['handle']} still in rate limit cooldown")
                    continue
            
            available.append(acc)
        
        if not available:
            print("! All accounts are rate-limited")
            return None
        
        # Calculate weights (inverse of usage count)
        # Formula: weight = 1000 / (usage_count + 1)
        # This gives unused accounts (count=0) the highest weight
        weights = []
        for acc in available:
            usage = acc['action_count']
            weight = 1000 / (usage + 1)
            weights.append(weight)
        
        # Weighted random selection
        selected = random.choices(available, weights=weights, k=1)[0]
        
        print(f"✓ Selected account: {selected['handle']} (used {selected['action_count']} times today)")
        
        # Return full account details from accounts table
        accounts_list = await self.db.get_accounts(enabled_only=True)
        for acc in accounts_list:
            if acc['id'] == selected['id']:
                return acc
        
        return None

    async def record_success(self, account_id: int):
        """Record successful action"""
        await self.db.record_account_usage(account_id)

    async def record_rate_limit(self, account_id: int):
        """Record rate limit hit"""
        await self.db.record_rate_limit(account_id)
        print(f"⚠️ Account {account_id} hit rate limit, cooldown for {self.rate_limit_cooldown_minutes} minutes")
