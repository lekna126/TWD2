import asyncio
import re
from datetime import datetime, timedelta
from app.database import Database
from app.twitter_client import TwitterClient
from app.ai_classifier import AIClassifier
from config.settings import POLL_INTERVAL_SECONDS

POST_EXPIRY_DAYS = 5
PINNED_POST_EXPIRY_DAYS = 30        # Pinned tweets stay relevant much longer
LOW_PRIORITY_MIN_REPLIES = 5
MENTIONS_INTERVAL_SECONDS = 20 * 60  # 20 minutes


class SimpleWorker:
    def __init__(self, db: Database, classifier: AIClassifier, telegram_bot):
        self.db = db
        self.classifier = classifier
        self.telegram_bot = telegram_bot
        self.running = False
        self.last_poll = None
        self.poll_count = 0
        self.retrain_every = 5

    async def start(self):
        self.running = True
        print("Worker started — monitoring project posts, replies, and mentions")
        await self.classifier.load_keywords_from_db(self.db)

        # On startup: pull last 3 pre-existing posts per project, 72hr monitoring window
        print("Seeding pre-existing posts from project handles...")
        async with TwitterClient() as twitter:
            await self.seed_recent_posts(twitter)

        await asyncio.gather(
            self.poll_loop(),
            self.mentions_loop(),
        )

    async def seed_recent_posts(self, twitter: TwitterClient):
        """On startup: grab the 3 most recent posts already on the handle and track for 72 hrs."""
        projects = await self.db.get_projects(enabled_only=True)
        if not projects:
            return

        for project in projects:
            handle = project['handle'].lstrip('@')
            try:
                result = await twitter.get_user_last_tweets(handle)
                tweets = result.get('tweets', [])[:3]   # 3 most recent only
                expires_at = (datetime.now() + timedelta(hours=72)).isoformat()
                seeded = 0

                for tweet in tweets:
                    tweet_id = str(tweet.get('id', ''))
                    if not tweet_id:
                        continue
                    tweet_text = tweet.get('text', '')
                    tweet_url = tweet.get('url') or f"https://twitter.com/{handle}/status/{tweet_id}"

                    added = await self.db.add_monitored_post(
                        project_handle=f"@{handle}",
                        tweet_id=tweet_id,
                        tweet_url=tweet_url,
                        tweet_text=tweet_text,
                        expires_at=expires_at,
                    )
                    if added:
                        seeded += 1

                print(f"  @{handle}: {seeded} pre-existing posts seeded (72hr window)")

                # Also monitor the pinned tweet if one exists
                await self._seed_pinned_tweet(twitter, handle, f"@{handle}", tweets)

            except Exception as e:
                print(f"  ! Error seeding posts for @{handle}: {e}")

    async def _seed_pinned_tweet(self, twitter: TwitterClient, handle: str,
                                  project_handle: str, fetched_tweets: list) -> bool:
        """
        Fetch the project handle's pinned tweet and add it to monitored posts.
        If no pinned tweet exists the method exits silently.
        Returns True if a pinned tweet was newly registered.
        """
        try:
            user_info = await twitter.get_user_by_handle(handle)
            if not user_info:
                return False

            # twitterapi.io may surface the pinned tweet ID under different field names
            pinned_id = (
                str(user_info.get('pinnedTweetId') or '')
                or str(user_info.get('pinned_tweet_id') or '')
            )
            # Also check a nested pinnedTweet object
            if not pinned_id:
                pinned_obj = user_info.get('pinnedTweet') or {}
                pinned_id = str(pinned_obj.get('id') or '')

            if not pinned_id:
                print(f"  @{handle}: no pinned tweet found")
                return False

            # Reuse the tweet text from the already-fetched timeline if available
            # (pinned tweet often appears at the top of get_user_last_tweets)
            tweet_text = ''
            for t in fetched_tweets:
                if str(t.get('id', '')) == pinned_id:
                    tweet_text = t.get('text', '')
                    break

            tweet_url = f"https://twitter.com/{handle}/status/{pinned_id}"
            expires_at = (datetime.now() + timedelta(days=PINNED_POST_EXPIRY_DAYS)).isoformat()

            added = await self.db.add_monitored_post(
                project_handle=project_handle,
                tweet_id=pinned_id,
                tweet_url=tweet_url,
                tweet_text=tweet_text or '[Pinned Tweet]',
                expires_at=expires_at,
            )

            if added:
                print(f"  @{handle}: pinned tweet {pinned_id} added (30-day window)")
            else:
                print(f"  @{handle}: pinned tweet {pinned_id} already tracked")
            return added

        except Exception as e:
            print(f"  ! Error fetching pinned tweet for @{handle}: {e}")
            return False

    async def poll_loop(self):
        while self.running:
            try:
                print(f"\nPolling projects...")

                async with TwitterClient() as twitter:
                    await self.fetch_new_posts(twitter)
                    await self.check_post_replies(twitter)

                # Maintenance: update low-priority flags, delete expired posts
                await self.db.check_72_hour_posts()
                await self.db.delete_expired_posts()

                self.last_poll = datetime.now().isoformat()
                self.poll_count += 1

                if self.poll_count % self.retrain_every == 0:
                    await self.retrain_from_feedback()

                print(f"Poll complete. Waiting {POLL_INTERVAL_SECONDS}s...")
                await asyncio.sleep(POLL_INTERVAL_SECONDS)

            except Exception as e:
                print(f"! Error in poll_loop: {e}")
                await asyncio.sleep(60)

    async def fetch_new_posts(self, twitter: TwitterClient):
        """Fetch recent posts FROM each project handle and register them for monitoring."""
        projects = await self.db.get_projects(enabled_only=True)
        if not projects:
            return

        for project in projects:
            handle = project['handle'].lstrip('@')
            try:
                result = await twitter.get_user_last_tweets(handle)
                all_tweets = result.get('tweets', [])

                # If this project has never been polled before (last_tweet_id is NULL),
                # treat it as a first-time seed and cap at 3 posts — same as seed_recent_posts.
                # This prevents a mid-runtime project addition from bulk-registering 20 posts.
                is_new_project = not project.get('last_tweet_id')
                tweets = all_tweets[:3] if is_new_project else all_tweets

                expires_at = (datetime.now() + timedelta(days=POST_EXPIRY_DAYS)).isoformat()
                new_count = 0
                latest_tweet_id = None

                for tweet in tweets:
                    tweet_id = str(tweet.get('id', ''))
                    if not tweet_id:
                        continue
                    if latest_tweet_id is None:
                        latest_tweet_id = tweet_id   # first tweet is most recent
                    tweet_text = tweet.get('text', '')
                    tweet_url = f"https://twitter.com/{handle}/status/{tweet_id}"

                    added = await self.db.add_monitored_post(
                        project_handle=f"@{handle}",
                        tweet_id=tweet_id,
                        tweet_url=tweet_url,
                        tweet_text=tweet_text,
                        expires_at=expires_at,
                    )
                    if added:
                        new_count += 1

                # Persist the most-recent tweet ID so future polls know this project is seeded
                if latest_tweet_id:
                    await self.db.update_project(f"@{handle}", last_tweet_id=latest_tweet_id)

                # For newly added projects, also seed the pinned tweet (pass full list
                # so _seed_pinned_tweet can reuse tweet text if it appears in the timeline)
                if is_new_project:
                    await self._seed_pinned_tweet(twitter, handle, f"@{handle}", all_tweets)

                label = "(first-time seed, capped at 3)" if is_new_project else ""
                print(f"  @{handle}: {new_count} new posts registered, {len(tweets) - new_count} already tracked {label}".strip())

            except Exception as e:
                print(f"  ! Error fetching posts for @{handle}: {e}")

    async def check_post_replies(self, twitter: TwitterClient):
        """Check replies on all monitored posts that are due for a check."""
        posts = await self.db.get_monitored_posts(due_for_check='replies')
        if not posts:
            print("  No posts due for reply check")
            return

        print(f"  Checking replies on {len(posts)} posts...")

        for post in posts:
            tweet_id = post['tweet_id']
            project_handle = post['project_handle']
            own_handle = project_handle.lstrip('@').lower()

            try:
                result = await twitter.get_tweet_replies(tweet_id)
                replies = result.get('tweets', [])

                # Take the max of current API count and stored count (API pages vary)
                stored_count = post.get('reply_count', 0)
                reply_count = max(len(replies), stored_count)

                # Batch-fetch already-seen reply IDs for this post (one DB call)
                seen_ids = await self.db.get_seen_reply_ids(tweet_id)
                newly_seen = []

                for reply in replies:
                    reply_id = str(reply.get('id', ''))
                    if not reply_id:
                        continue

                    reply_text = reply.get('text', '')
                    reply_author = reply.get('author', {}).get('userName', 'unknown')

                    # Skip replies from the project handle itself
                    if reply_author.lower() == own_handle:
                        continue

                    # Skip already-seen replies (covers both issues and skipped replies)
                    if reply_id in seen_ids:
                        continue

                    # Mark as seen regardless of classification outcome
                    newly_seen.append(reply_id)

                    # Skip if already an issue in DB (edge case: seen_ids set out of date)
                    if await self.db.get_issue_by_tweet_id(reply_id):
                        continue

                    label, confidence, features = self.classifier.classify(reply_text)
                    print(f"    [reply] @{reply_author}: '{reply_text[:70]}' → {label} ({confidence:.0%})")
                    if label in ('skip', 'rejected'):
                        continue

                    issue_type = 'complaint' if label in ['complaint', 'urgent'] else 'question'
                    is_urgent = label == 'urgent'
                    reply_url = f"https://twitter.com/{reply_author}/status/{reply_id}"

                    issue_id = await self.db.create_issue(
                        tweet_id=reply_id,
                        tweet_text=reply_text,
                        tweet_author=reply_author,
                        tweet_url=reply_url,
                        project_handle=project_handle,
                        issue_type=issue_type,
                        confidence=confidence,
                        is_urgent=is_urgent,
                    )

                    if issue_id:
                        print(f"    New {issue_type} from @{reply_author} ({confidence:.0%}) on post {tweet_id}")
                        if self.telegram_bot:
                            await self.telegram_bot.send_issue_notification({
                                'id': issue_id,
                                'tweet_text': reply_text,
                                'tweet_author': reply_author,
                                'tweet_url': reply_url,
                                'project_handle': project_handle,
                                'issue_type': issue_type,
                                'confidence': confidence,
                                'is_urgent': is_urgent,
                            })

                # Persist all newly-seen reply IDs so they won't be re-classified next cycle
                await self.db.mark_replies_seen(newly_seen, tweet_id)

                await self.db.update_monitored_post(
                    tweet_id,
                    last_checked_replies=datetime.now().isoformat(),
                    reply_count=reply_count,
                )

            except Exception as e:
                print(f"  ! Error checking replies for post {tweet_id}: {e}")

    async def mentions_loop(self):
        """Every 20 minutes: check direct mentions/tags of each project handle."""
        while self.running:
            try:
                projects = await self.db.get_projects(enabled_only=True)
                if projects:
                    print(f"\n[Mentions] Checking {len(projects)} projects...")
                    async with TwitterClient() as twitter:
                        for project in projects:
                            handle = project['handle'].lstrip('@')
                            try:
                                result = await twitter.get_user_mentions(handle)
                                tweets = result.get('tweets', [])
                                print(f"  @{handle}: {len(tweets)} mentions found")

                                # Batch-fetch already-seen mention IDs (one DB call per project)
                                project_tag = f"@{handle}"
                                seen_ids = await self.db.get_seen_mention_ids(project_tag)
                                newly_seen = []

                                # Compiled once per project.
                                # Matches: @handle  |  bare handle word  |  project name word(s)
                                # Using the project name the user provided (e.g. "Now Wallet")
                                # is more accurate than guessing from the handle alone.
                                # \b word-boundary prevents false matches from usernames like
                                # @BlueLedger or @NileLedger whose handles embed the project name.
                                project_name = project.get('name', '').strip()
                                name_alt = (
                                    rf'|\b{re.escape(project_name)}\b'
                                    if project_name and project_name.lower() != handle.lower()
                                    else ''
                                )
                                mention_pattern = re.compile(
                                    rf'(?:@{re.escape(handle)}|\b{re.escape(handle)}\b{name_alt})',
                                    re.IGNORECASE
                                )

                                for tweet in tweets:
                                    tweet_id = str(tweet.get('id', ''))
                                    if not tweet_id:
                                        continue

                                    text = tweet.get('text', '')
                                    author = tweet.get('author', {}).get('userName', 'unknown')

                                    if not mention_pattern.search(text):
                                        print(f"    [mention] Skipped @{author} — '{handle}' not in tweet body")
                                        continue

                                    # Mark as seen regardless of outcome (prevents re-processing)
                                    if tweet_id not in seen_ids:
                                        newly_seen.append(tweet_id)

                                    # Skip already-seen mentions
                                    if tweet_id in seen_ids:
                                        continue

                                    if await self.db.get_issue_by_tweet_id(tweet_id):
                                        continue

                                    label, confidence, features = self.classifier.classify(text)
                                    print(f"    [mention] @{author}: '{text[:70]}' → {label} ({confidence:.0%})")

                                    if label in ('skip', 'rejected'):
                                        continue

                                    issue_type = 'complaint' if label in ['complaint', 'urgent'] else 'question'
                                    is_urgent = label == 'urgent'
                                    tweet_url = f"https://twitter.com/{author}/status/{tweet_id}"

                                    issue_id = await self.db.create_issue(
                                        tweet_id=tweet_id,
                                        tweet_text=text,
                                        tweet_author=author,
                                        tweet_url=tweet_url,
                                        project_handle=project_tag,
                                        issue_type=issue_type,
                                        confidence=confidence,
                                        is_urgent=is_urgent,
                                    )

                                    if issue_id:
                                        print(f"    [Mention] New {issue_type} from @{author} ({confidence:.0%})")
                                        if self.telegram_bot:
                                            await self.telegram_bot.send_issue_notification({
                                                'id': issue_id,
                                                'tweet_text': text,
                                                'tweet_author': author,
                                                'tweet_url': tweet_url,
                                                'project_handle': project_tag,
                                                'issue_type': issue_type,
                                                'confidence': confidence,
                                                'is_urgent': is_urgent,
                                            })

                                # Persist all newly-seen mention IDs
                                await self.db.mark_mentions_seen(newly_seen, project_tag)

                            except Exception as e:
                                print(f"  ! Error fetching mentions for @{handle}: {e}")

            except Exception as e:
                print(f"! Error in mentions_loop: {e}")

            await asyncio.sleep(MENTIONS_INTERVAL_SECONDS)

    async def retrain_from_feedback(self) -> bool:
        """Retrain classifier from accumulated approve/reject decisions in the database."""
        training_data = await self.db.get_training_data()

        if len(training_data) < 5:
            print(f"! Not enough training data ({len(training_data)} samples), need at least 5")
            return False

        texts = [d['tweet_text'] for d in training_data]
        labels = [d['label'] for d in training_data]

        success = self.classifier.retrain(texts, labels)
        if success:
            print(f"Retrained classifier with {len(texts)} samples from feedback")
        return success
