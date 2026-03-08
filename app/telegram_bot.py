import asyncio
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    MessageHandler, ContextTypes, filters,
)
from config.settings import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


class TelegramNotifier:
    def __init__(self, db, on_approve=None, on_reject=None, on_action=None):
        self.bot_token = TELEGRAM_BOT_TOKEN
        self.chat_id = TELEGRAM_CHAT_ID
        self.db = db
        self.on_approve = on_approve
        self.on_reject = on_reject
        self.on_action = on_action          # async (issue_id, action_type, message) -> bool
        self.app = None
        self.bot = None

        # Track messages awaiting a typed reply: {message_id: {issue_id, action_type}}
        self.pending_actions: dict = {}

    async def start(self):
        """Start the Telegram bot. Fails silently so the app still runs without it."""
        if not self.bot_token or not self.chat_id:
            print("! Telegram not configured — skipping")
            return

        try:
            self.app = Application.builder().token(self.bot_token).build()
            self.bot = self.app.bot

            # Inline button callbacks
            self.app.add_handler(CallbackQueryHandler(self.handle_callback))

            # Text commands: /approve <id>  /reject <id>  /pending
            self.app.add_handler(CommandHandler("approve", self.handle_approve_command))
            self.app.add_handler(CommandHandler("reject",  self.handle_reject_command))
            self.app.add_handler(CommandHandler("pending", self.handle_pending_command))

            # Catch text replies to bot messages (for send-message-from-Telegram flow)
            self.app.add_handler(
                MessageHandler(filters.TEXT & filters.REPLY, self.handle_reply_message)
            )

            await self.app.initialize()
            await self.app.start()
            await self.app.updater.start_polling()

            print("✓ Telegram bot started (two-way: /approve, /reject, /pending)")
        except Exception as e:
            print(f"! Telegram bot failed to start: {e}")
            print("  Dashboard and worker will continue without Telegram notifications.")
            self.app = None
            self.bot = None

    async def stop(self):
        if self.app:
            try:
                await self.app.updater.stop()
                await self.app.stop()
                await self.app.shutdown()
            except Exception as e:
                print(f"! Error stopping Telegram bot: {e}")

    # ── Outbound ─────────────────────────────────────────────────────────────

    async def send_issue_notification(self, issue: dict):
        """Send notification about new issue with approve/reject inline buttons."""
        if not self.bot or not self.chat_id:
            return

        issue_type = issue.get('issue_type', 'unknown').upper()
        confidence = issue.get('confidence', 0) * 100
        urgent_emoji = "🚨" if issue.get('is_urgent') else "⚠️"

        tweet_text = issue.get('tweet_text', '')[:200]
        for char in ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
            tweet_text = tweet_text.replace(char, '')

        message = (
            f"{urgent_emoji} New {issue_type} (confidence: {confidence:.0f}%)\n\n"
            f"User: @{issue.get('tweet_author', 'unknown')}\n"
            f"Project: {issue.get('project_handle', 'unknown')}\n\n"
            f"Tweet:\n{tweet_text}\n\n"
            f"Link: {issue.get('tweet_url', '')}"
        )

        keyboard = [[
            InlineKeyboardButton("✅ Approve", callback_data=f"approve_{issue['id']}"),
            InlineKeyboardButton("❌ Reject",  callback_data=f"reject_{issue['id']}")
        ]]

        try:
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                reply_markup=InlineKeyboardMarkup(keyboard),
                disable_web_page_preview=False,
            )
        except Exception as e:
            print(f"Error sending Telegram notification: {e}")

    async def send_message(self, text: str):
        """Send a plain text message."""
        if not self.bot or not self.chat_id:
            return
        try:
            await self.bot.send_message(chat_id=self.chat_id, text=text)
        except Exception as e:
            print(f"Error sending message: {e}")

    # ── Command handlers ─────────────────────────────────────────────────────

    async def handle_approve_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/approve <issue_id>  — mark issue as approved (AI training signal)."""
        if not context.args:
            await update.message.reply_text("Usage: /approve <issue_id>")
            return
        try:
            issue_id = int(context.args[0])
            issue = await self.db.get_issue(issue_id)
            if not issue:
                await update.message.reply_text(f"Issue #{issue_id} not found.")
                return
            if issue['status'] not in ('pending', 'awaiting_message'):
                await update.message.reply_text(
                    f"Issue #{issue_id} is already {issue['status']}."
                )
                return
            await self.db.approve_issue(issue_id, "", "")
            await update.message.reply_text(
                f"✅ Issue #{issue_id} approved.\n"
                f"Tip: use the dashboard to send a reply/DM, or pick an action in the notification."
            )
        except ValueError:
            await update.message.reply_text("Invalid issue ID — must be a number.")
        except Exception as e:
            await update.message.reply_text(f"Error: {e}")

    async def handle_reject_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/reject <issue_id> [reason]  — mark issue as rejected."""
        if not context.args:
            await update.message.reply_text("Usage: /reject <issue_id> [reason]")
            return
        try:
            issue_id = int(context.args[0])
            reason = " ".join(context.args[1:]) if len(context.args) > 1 else "rejected_via_telegram"
            issue = await self.db.get_issue(issue_id)
            if not issue:
                await update.message.reply_text(f"Issue #{issue_id} not found.")
                return
            if issue['status'] not in ('pending', 'awaiting_message'):
                await update.message.reply_text(
                    f"Issue #{issue_id} is already {issue['status']}."
                )
                return
            await self.db.reject_issue(issue_id, reason)
            await update.message.reply_text(f"❌ Issue #{issue_id} rejected.")
        except ValueError:
            await update.message.reply_text("Invalid issue ID — must be a number.")
        except Exception as e:
            await update.message.reply_text(f"Error: {e}")

    async def handle_pending_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/pending — list the 5 most recent pending issues."""
        try:
            issues = await self.db.get_issues(status='pending', limit=5)
            if not issues:
                await update.message.reply_text("No pending issues.")
                return
            lines = ["📋 *Pending issues:*\n"]
            for i in issues:
                urgent = "🚨" if i.get('is_urgent') else "⚠️"
                lines.append(
                    f"{urgent} *#{i['id']}* [{i['issue_type'].upper()}] "
                    f"@{i['tweet_author']} → {i['project_handle']}\n"
                    f"_{i['tweet_text'][:80]}…_\n"
                    f"/approve {i['id']}  |  /reject {i['id']}\n"
                )
            await update.message.reply_text("\n".join(lines), parse_mode='Markdown')
        except Exception as e:
            await update.message.reply_text(f"Error: {e}")

    # ── Reply-to-message handler ──────────────────────────────────────────────

    async def handle_reply_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        When the user replies to a bot message that is awaiting a response text,
        use that text to execute the chosen Twitter action (DM / reply / quote).
        """
        if not update.message or not update.message.reply_to_message:
            return

        replied_to_id = update.message.reply_to_message.message_id
        if replied_to_id not in self.pending_actions:
            return  # Not a pending action — ignore

        pending = self.pending_actions.pop(replied_to_id)
        issue_id   = pending['issue_id']
        action_type = pending['action_type']
        message_text = update.message.text

        await update.message.reply_text(f"⟳ Sending {action_type.upper()}…")

        if self.on_action:
            try:
                success = await self.on_action(issue_id, action_type, message_text)
                if success:
                    await update.message.reply_text(
                        f"✅ {action_type.upper()} sent for issue #{issue_id}"
                    )
                else:
                    await update.message.reply_text(
                        f"❌ Failed to send {action_type} for issue #{issue_id}. "
                        f"Check account credentials or follow relationship."
                    )
            except Exception as e:
                await update.message.reply_text(f"❌ Error: {e}")
        else:
            await update.message.reply_text(
                "Action callback not configured — use the dashboard to send."
            )

    # ── Inline button callbacks ───────────────────────────────────────────────

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline button presses on issue notifications."""
        query = update.callback_query
        await query.answer()

        data = query.data
        issue_id = int(data.split('_')[1])

        if data.startswith('approve_'):
            keyboard = [
                [InlineKeyboardButton("💬 DM User",         callback_data=f"action_dm_{issue_id}")],
                [InlineKeyboardButton("💭 Reply to Tweet",  callback_data=f"action_reply_{issue_id}")],
                [InlineKeyboardButton("📢 Quote Tweet",     callback_data=f"action_quote_{issue_id}")],
                [InlineKeyboardButton("« Back",             callback_data=f"back_{issue_id}")],
            ]
            await query.edit_message_text(
                text=f"{query.message.text}\n\n*Choose action:*",
                parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

        elif data.startswith('reject_'):
            await self.db.reject_issue(issue_id, "rejected_via_telegram")
            await query.edit_message_text(
                text=f"{query.message.text}\n\n❌ *REJECTED*",
                parse_mode='Markdown',
            )
            if self.on_reject:
                await self.on_reject(issue_id)

        elif data.startswith('action_'):
            parts = data.split('_')
            action_type = parts[1]   # dm | reply | quote

            await self.db.update_issue(issue_id, action_type=action_type, status='awaiting_message')

            new_text = (
                f"{query.message.text}\n\n"
                f"✅ *{action_type.upper()}* selected\n"
                f"💬 *Reply to this message* with the text you want to send:"
            )
            await query.edit_message_text(text=new_text, parse_mode='Markdown')

            # Store state so handle_reply_message can pick it up
            self.pending_actions[query.message.message_id] = {
                'issue_id':   issue_id,
                'action_type': action_type,
            }

            if self.on_approve:
                await self.on_approve(issue_id, action_type)

        elif data.startswith('back_'):
            keyboard = [[
                InlineKeyboardButton("✅ Approve", callback_data=f"approve_{issue_id}"),
                InlineKeyboardButton("❌ Reject",  callback_data=f"reject_{issue_id}"),
            ]]
            original_text = query.message.text.split('\n\n*Choose action:*')[0]
            await query.edit_message_text(
                text=original_text,
                parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
