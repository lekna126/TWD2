import aiosqlite
import json
from datetime import datetime
from pathlib import Path
from config.settings import DATABASE_PATH

class Database:
    def __init__(self):
        self.db_path = DATABASE_PATH
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = None

    async def connect(self):
        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row
        await self.initialize_schema()

    async def close(self):
        if self.db:
            await self.db.close()

    async def initialize_schema(self):
        await self.db.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                handle TEXT UNIQUE NOT NULL,
                enabled INTEGER DEFAULT 1,
                keywords TEXT,
                last_tweet_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                handle TEXT UNIQUE NOT NULL,
                auth_token TEXT NOT NULL,
                ct0 TEXT NOT NULL,
                proxy TEXT,
                enabled INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            
            CREATE TABLE IF NOT EXISTS monitored_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_handle TEXT NOT NULL,
                tweet_id TEXT UNIQUE NOT NULL,
                tweet_url TEXT NOT NULL,
                tweet_text TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL,
                last_checked_replies TIMESTAMP,
                last_reply_id TEXT,
                last_checked_quotes TIMESTAMP,
                last_quote_id TEXT,
                reply_count INTEGER DEFAULT 0,
                is_low_priority INTEGER DEFAULT 0,
                check_interval_minutes INTEGER DEFAULT 5
            );
            
            CREATE TABLE IF NOT EXISTS account_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                usage_date DATE NOT NULL,
                action_count INTEGER DEFAULT 0,
                last_rate_limit TIMESTAMP,
                FOREIGN KEY (account_id) REFERENCES accounts(id),
                UNIQUE(account_id, usage_date)
            );
            
            CREATE TABLE IF NOT EXISTS keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT NOT NULL,
                category TEXT NOT NULL,
                enabled INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tweet_id TEXT UNIQUE NOT NULL,
                tweet_text TEXT NOT NULL,
                tweet_author TEXT NOT NULL,
                tweet_url TEXT NOT NULL,
                project_handle TEXT NOT NULL,
                
                issue_type TEXT NOT NULL,
                confidence REAL NOT NULL,
                is_urgent INTEGER DEFAULT 0,
                
                status TEXT DEFAULT 'pending',
                assigned_to TEXT,
                action_type TEXT,
                action_message TEXT,
                action_timestamp TIMESTAMP,
                
                user_feedback TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                
                FOREIGN KEY (project_handle) REFERENCES projects(handle)
            );

            CREATE TABLE IF NOT EXISTS training_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tweet_text TEXT NOT NULL,
                features TEXT NOT NULL,
                label TEXT NOT NULL,
                source TEXT DEFAULT 'user_feedback',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                content TEXT NOT NULL,
                category TEXT NOT NULL,
                usage_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS conversation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                issue_id INTEGER NOT NULL,
                tweet_id TEXT NOT NULL,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                is_reply INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (issue_id) REFERENCES issues(id)
            );

            CREATE TABLE IF NOT EXISTS app_config (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS seen_replies (
                reply_id TEXT PRIMARY KEY,
                post_tweet_id TEXT NOT NULL,
                seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_issues_status ON issues(status);
            CREATE INDEX IF NOT EXISTS idx_issues_project ON issues(project_handle);
            CREATE INDEX IF NOT EXISTS idx_issues_created ON issues(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_seen_replies_post ON seen_replies(post_tweet_id);

            CREATE TABLE IF NOT EXISTS seen_mentions (
                mention_id     TEXT NOT NULL,
                project_handle TEXT NOT NULL,
                seen_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (mention_id, project_handle)
            );
            CREATE INDEX IF NOT EXISTS idx_seen_mentions_project ON seen_mentions(project_handle);
        """)
        await self.db.commit()

    # ===== PROJECTS =====
    async def add_project(self, name: str, handle: str, keywords: list = None):
        keywords_json = json.dumps(keywords) if keywords else None
        await self.db.execute(
            "INSERT INTO projects (name, handle, keywords) VALUES (?, ?, ?)",
            (name, handle, keywords_json)
        )
        await self.db.commit()

    async def get_projects(self, enabled_only=True):
        query = "SELECT * FROM projects"
        if enabled_only:
            query += " WHERE enabled = 1"
        async with self.db.execute(query) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def update_project(self, handle: str, **kwargs):
        updates = []
        values = []
        for key, value in kwargs.items():
            if key == "keywords" and isinstance(value, list):
                value = json.dumps(value)
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(handle)
        await self.db.execute(
            f"UPDATE projects SET {', '.join(updates)} WHERE handle = ?",
            values
        )
        await self.db.commit()

    async def delete_project(self, handle: str):
        await self.db.execute("DELETE FROM projects WHERE handle = ?", (handle,))
        await self.db.commit()

    # ===== ACCOUNTS =====
    async def add_account(self, handle: str, auth_token: str, ct0: str, proxy: str = ""):
        await self.db.execute(
            "INSERT INTO accounts (handle, auth_token, ct0, proxy) VALUES (?, ?, ?, ?)",
            (handle, auth_token, ct0, proxy)
        )
        await self.db.commit()

    async def get_accounts(self, enabled_only=True):
        query = "SELECT * FROM accounts"
        if enabled_only:
            query += " WHERE enabled = 1"
        async with self.db.execute(query) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def update_account(self, handle: str, **kwargs):
        updates = []
        values = []
        for key, value in kwargs.items():
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(handle)
        await self.db.execute(
            f"UPDATE accounts SET {', '.join(updates)} WHERE handle = ?",
            values
        )
        await self.db.commit()

    async def delete_account(self, handle: str):
        await self.db.execute("DELETE FROM accounts WHERE handle = ?", (handle,))
        await self.db.commit()

    # ===== ISSUES =====
    async def create_issue(self, tweet_id: str, tweet_text: str, tweet_author: str,
                          tweet_url: str, project_handle: str, issue_type: str,
                          confidence: float, is_urgent: bool = False):
        try:
            cursor = await self.db.execute("""
                INSERT INTO issues (tweet_id, tweet_text, tweet_author, tweet_url, 
                                  project_handle, issue_type, confidence, is_urgent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (tweet_id, tweet_text, tweet_author, tweet_url, project_handle,
                  issue_type, confidence, 1 if is_urgent else 0))
            await self.db.commit()
            return cursor.lastrowid
        except aiosqlite.IntegrityError:
            return None

    async def get_issues(self, status=None, project_handle=None, limit=100):
        query = "SELECT * FROM issues WHERE 1=1"
        params = []
        
        if status:
            query += " AND status = ?"
            params.append(status)
        
        if project_handle:
            query += " AND project_handle = ?"
            params.append(project_handle)
        
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        
        async with self.db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_issue(self, issue_id: int):
        async with self.db.execute("""
            SELECT * FROM issues WHERE id = ?
        """, (issue_id,)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None
    
    async def get_issue_by_tweet_id(self, tweet_id: str):
        """Check if tweet is already processed"""
        async with self.db.execute("""
            SELECT * FROM issues WHERE tweet_id = ?
        """, (tweet_id,)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_seen_reply_ids(self, post_tweet_id: str) -> set:
        """Return the set of reply IDs already processed for a given post."""
        async with self.db.execute(
            "SELECT reply_id FROM seen_replies WHERE post_tweet_id = ?", (post_tweet_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return {row['reply_id'] for row in rows}

    async def mark_replies_seen(self, reply_ids: list, post_tweet_id: str):
        """Record reply IDs as seen so they are not re-classified on the next poll."""
        if not reply_ids:
            return
        await self.db.executemany(
            "INSERT OR IGNORE INTO seen_replies (reply_id, post_tweet_id) VALUES (?, ?)",
            [(rid, post_tweet_id) for rid in reply_ids]
        )
        await self.db.commit()

    async def get_seen_mention_ids(self, project_handle: str) -> set:
        """Return the set of mention IDs already processed for a given project handle."""
        async with self.db.execute(
            "SELECT mention_id FROM seen_mentions WHERE project_handle = ?", (project_handle,)
        ) as cursor:
            rows = await cursor.fetchall()
            return {row['mention_id'] for row in rows}

    async def mark_mentions_seen(self, mention_ids: list, project_handle: str):
        """Record mention IDs as seen so they are not re-processed on the next cycle."""
        if not mention_ids:
            return
        await self.db.executemany(
            "INSERT OR IGNORE INTO seen_mentions (mention_id, project_handle) VALUES (?, ?)",
            [(mid, project_handle) for mid in mention_ids]
        )
        await self.db.commit()

    async def update_issue(self, issue_id: int, **kwargs):
        kwargs['updated_at'] = datetime.now().isoformat()
        updates = []
        values = []
        for key, value in kwargs.items():
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(issue_id)
        await self.db.execute(
            f"UPDATE issues SET {', '.join(updates)} WHERE id = ?",
            values
        )
        await self.db.commit()

    async def approve_issue(self, issue_id: int, action_type: str, message: str):
        await self.update_issue(
            issue_id,
            status='approved',
            action_type=action_type,
            action_message=message,
            action_timestamp=datetime.now().isoformat()
        )

    async def reject_issue(self, issue_id: int, reason: str = ""):
        await self.update_issue(
            issue_id,
            status='rejected',
            user_feedback=reason
        )

    async def complete_issue(self, issue_id: int):
        await self.update_issue(issue_id, status='completed')

    # ===== TRAINING DATA =====
    async def add_training_data(self, tweet_text: str, features: dict, label: str, source: str = 'user_feedback'):
        await self.db.execute(
            "INSERT INTO training_data (tweet_text, features, label, source) VALUES (?, ?, ?, ?)",
            (tweet_text, json.dumps(features), label, source)
        )
        await self.db.commit()

    async def get_training_data(self):
        async with self.db.execute("SELECT * FROM training_data ORDER BY created_at DESC") as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_training_data_count(self) -> int:
        async with self.db.execute("SELECT COUNT(*) as count FROM training_data") as cursor:
            row = await cursor.fetchone()
            return row['count'] if row else 0

    # ===== TEMPLATES =====
    async def add_template(self, name: str, content: str, category: str):
        await self.db.execute(
            "INSERT INTO templates (name, content, category) VALUES (?, ?, ?)",
            (name, content, category)
        )
        await self.db.commit()

    async def get_templates(self, category=None):
        query = "SELECT * FROM templates"
        params = []
        if category:
            query += " WHERE category = ?"
            params.append(category)
        query += " ORDER BY usage_count DESC, name ASC"
        
        async with self.db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def update_template(self, template_id: int, **kwargs):
        updates = []
        values = []
        for key, value in kwargs.items():
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(template_id)
        await self.db.execute(
            f"UPDATE templates SET {', '.join(updates)} WHERE id = ?",
            values
        )
        await self.db.commit()

    async def increment_template_usage(self, template_id: int):
        await self.db.execute(
            "UPDATE templates SET usage_count = usage_count + 1 WHERE id = ?",
            (template_id,)
        )
        await self.db.commit()

    async def delete_template(self, template_id: int):
        await self.db.execute("DELETE FROM templates WHERE id = ?", (template_id,))
        await self.db.commit()

    # ===== CONVERSATION HISTORY =====
    async def add_conversation_entry(self, issue_id: int, tweet_id: str, author: str, text: str, is_reply: bool = False):
        await self.db.execute(
            "INSERT INTO conversation_history (issue_id, tweet_id, author, text, is_reply) VALUES (?, ?, ?, ?, ?)",
            (issue_id, tweet_id, author, text, 1 if is_reply else 0)
        )
        await self.db.commit()

    async def get_conversation_history(self, issue_id: int):
        async with self.db.execute(
            "SELECT * FROM conversation_history WHERE issue_id = ? ORDER BY created_at ASC",
            (issue_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # ===== MONITORED POSTS =====
    async def add_monitored_post(self, project_handle: str, tweet_id: str, tweet_url: str, 
                                  tweet_text: str, expires_at: str):
        try:
            await self.db.execute("""
                INSERT INTO monitored_posts 
                (project_handle, tweet_id, tweet_url, tweet_text, expires_at)
                VALUES (?, ?, ?, ?, ?)
            """, (project_handle, tweet_id, tweet_url, tweet_text, expires_at))
            await self.db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

    async def get_monitored_posts(self, due_for_check=None):
        """Get posts that need monitoring.
        
        Args:
            due_for_check: 'replies', 'quotes', or None (all)
        """
        query = """
            SELECT * FROM monitored_posts 
            WHERE datetime(expires_at) > datetime('now')
        """
        params = []
        
        if due_for_check == 'replies':
            query += """ AND (
                last_checked_replies IS NULL OR 
                datetime(last_checked_replies, '+' || check_interval_minutes || ' minutes') <= datetime('now')
            )"""
        elif due_for_check == 'quotes':
            query += """ AND (
                last_checked_quotes IS NULL OR 
                datetime(last_checked_quotes, '+4 hours') <= datetime('now')
            )"""
        
        query += " ORDER BY created_at DESC"
        
        async with self.db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def update_monitored_post(self, tweet_id: str, **kwargs):
        updates = []
        values = []
        for key, value in kwargs.items():
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(tweet_id)
        await self.db.execute(
            f"UPDATE monitored_posts SET {', '.join(updates)} WHERE tweet_id = ?",
            values
        )
        await self.db.commit()

    async def check_72_hour_posts(self):
        """Find posts at 72 hours and mark low_priority if <5 replies"""
        await self.db.execute("""
            UPDATE monitored_posts 
            SET is_low_priority = 1, check_interval_minutes = 240
            WHERE datetime(created_at, '+72 hours') <= datetime('now')
            AND is_low_priority = 0
            AND reply_count < 5
        """)
        await self.db.commit()

    async def delete_expired_posts(self):
        """Delete posts past their expiry window and clean up their seen-reply records."""
        # Collect expired tweet IDs so we can purge their seen_replies too
        async with self.db.execute(
            "SELECT tweet_id FROM monitored_posts WHERE datetime(expires_at) <= datetime('now')"
        ) as cursor:
            rows = await cursor.fetchall()
            expired_ids = [row['tweet_id'] for row in rows]

        if expired_ids:
            placeholders = ','.join('?' for _ in expired_ids)
            await self.db.execute(
                f"DELETE FROM seen_replies WHERE post_tweet_id IN ({placeholders})",
                expired_ids
            )
            await self.db.execute(
                f"DELETE FROM monitored_posts WHERE tweet_id IN ({placeholders})",
                expired_ids
            )
        await self.db.commit()

    # ===== ACCOUNT USAGE =====
    async def record_account_usage(self, account_id: int):
        """Increment usage count for account today"""
        today = datetime.now().date().isoformat()
        await self.db.execute("""
            INSERT INTO account_usage (account_id, usage_date, action_count)
            VALUES (?, ?, 1)
            ON CONFLICT(account_id, usage_date) 
            DO UPDATE SET action_count = action_count + 1
        """, (account_id, today))
        await self.db.commit()

    async def record_rate_limit(self, account_id: int):
        """Record rate limit hit"""
        today = datetime.now().date().isoformat()
        now = datetime.now().isoformat()
        await self.db.execute("""
            INSERT INTO account_usage (account_id, usage_date, action_count, last_rate_limit)
            VALUES (?, ?, 0, ?)
            ON CONFLICT(account_id, usage_date) 
            DO UPDATE SET last_rate_limit = ?
        """, (account_id, today, now, now))
        await self.db.commit()

    async def get_account_usage_today(self):
        """Get today's usage stats for all accounts"""
        today = datetime.now().date().isoformat()
        async with self.db.execute("""
            SELECT 
                a.id, a.handle, a.enabled,
                COALESCE(u.action_count, 0) as action_count,
                u.last_rate_limit
            FROM accounts a
            LEFT JOIN account_usage u ON a.id = u.account_id AND u.usage_date = ?
            WHERE a.enabled = 1
            ORDER BY action_count ASC
        """, (today,)) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # ===== KEYWORDS =====
    async def add_keyword(self, keyword: str, category: str):
        """Add a keyword for monitoring"""
        try:
            await self.db.execute(
                "INSERT INTO keywords (keyword, category) VALUES (?, ?)",
                (keyword.lower(), category)
            )
            await self.db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

    async def get_keywords(self, enabled_only=True):
        """Get all keywords by category"""
        query = "SELECT * FROM keywords"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY category, keyword"
        
        async with self.db.execute(query) as cursor:
            rows = await cursor.fetchall()
            keywords_by_category = {}
            for row in rows:
                cat = row['category']
                if cat not in keywords_by_category:
                    keywords_by_category[cat] = []
                keywords_by_category[cat].append(row['keyword'])
            return keywords_by_category

    async def update_keyword(self, keyword_id: int, **kwargs):
        updates = []
        values = []
        for key, value in kwargs.items():
            updates.append(f"{key} = ?")
            values.append(value)
        
        values.append(keyword_id)
        await self.db.execute(
            f"UPDATE keywords SET {', '.join(updates)} WHERE id = ?",
            values
        )
        await self.db.commit()

    async def delete_keyword(self, keyword_id: int):
        await self.db.execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))
        await self.db.commit()

    async def get_all_keywords_list(self):
        """Get all keywords as simple list with their IDs"""
        async with self.db.execute("""
            SELECT id, keyword, category, enabled 
            FROM keywords 
            ORDER BY category, keyword
        """) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # ===== APP CONFIG =====
    async def get_config(self, key: str, default=None):
        async with self.db.execute(
            "SELECT value FROM app_config WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
            return row['value'] if row else default

    async def set_config(self, key: str, value: str):
        await self.db.execute(
            "INSERT INTO app_config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value))
        )
        await self.db.commit()

    # ===== STATS =====
    async def get_stats(self):
        async with self.db.execute("""
            SELECT 
                COUNT(*) as total_issues,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) as pending,
                SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END) as approved,
                SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) as rejected,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed
            FROM issues
        """) as cursor:
            row = await cursor.fetchone()
            stats = dict(row) if row else {}
        
        async with self.db.execute("SELECT COUNT(*) as count FROM projects WHERE enabled = 1") as cursor:
            row = await cursor.fetchone()
            stats['active_projects'] = row['count'] if row else 0
        
        async with self.db.execute("SELECT COUNT(*) as count FROM accounts WHERE enabled = 1") as cursor:
            row = await cursor.fetchone()
            stats['active_accounts'] = row['count'] if row else 0
        
        return stats
