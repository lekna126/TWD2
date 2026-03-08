import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Body
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional, List
from pathlib import Path

from app.database import Database
from app.ai_classifier import AIClassifier
from app.simple_worker import SimpleWorker
from app.account_manager import AccountManager
from app.telegram_bot import TelegramNotifier
from app.twitter_actions import TwitterActionClient
from app.twitter_client import TwitterClient
from config.settings import (
    HOST, PORT,
    COMPLAINT_KEYWORDS, QUESTION_KEYWORDS, URGENT_KEYWORDS, POSITIVE_KEYWORDS,
)

# Global instances
db = Database()
classifier = AIClassifier()
account_manager = None
worker = None
telegram_bot = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global worker, telegram_bot, account_manager

    await db.connect()
    print("✓ Database connected")

    account_manager = AccountManager(db)

    await initialize_templates()
    await initialize_keywords()

    async def telegram_on_action(issue_id: int, action_type: str, message: str) -> bool:
        """Execute a Twitter action triggered directly from Telegram."""
        issue = await db.get_issue(issue_id)
        if not issue:
            return False

        account = await account_manager.select_account()
        if not account:
            return False

        client = TwitterActionClient(
            account['auth_token'], account['ct0'], account.get('proxy') or None
        )
        success = False

        try:
            if action_type == 'dm':
                async with TwitterClient() as twitter:
                    user_info = await twitter.get_user_by_handle(issue['tweet_author'])
                    if not user_info:
                        return False
                    user_id = str(user_info.get('id') or user_info.get('userId') or '')
                    if not user_id:
                        return False
                    success = await client.send_dm(user_id, message)
            elif action_type == 'reply':
                success = await client.reply_to_tweet(issue['tweet_id'], message)
            elif action_type == 'quote':
                success = await client.quote_tweet(issue['tweet_id'], message)
        except Exception as e:
            print(f"! Telegram action error: {e}")
            return False

        if success:
            await account_manager.record_success(account['id'])
            await db.approve_issue(issue_id, action_type, message)
            await db.complete_issue(issue_id)
            clean_text = classifier._clean_text(issue['tweet_text'])
            features = classifier.extract_features(clean_text)
            await db.add_training_data(
                clean_text, features, issue['issue_type'], 'user_approved'
            )

        return success

    telegram_bot = TelegramNotifier(db, on_action=telegram_on_action)
    await telegram_bot.start()

    # Load persisted AI settings
    await apply_ai_settings()

    worker = SimpleWorker(db, classifier, telegram_bot)
    asyncio.create_task(worker.start())

    print(f"✓ Server ready on http://{HOST}:{PORT}")

    yield

    if worker:
        worker.running = False
    if telegram_bot:
        await telegram_bot.stop()
    await db.close()


app = FastAPI(title="Crypto Support Automation", lifespan=lifespan)

static_path = Path(__file__).parent.parent / "static"
app.mount("/static", StaticFiles(directory=str(static_path)), name="static")


# === MODELS ===

class Project(BaseModel):
    name: str
    handle: str
    keywords: Optional[List[str]] = None


class Account(BaseModel):
    handle: str
    auth_token: str
    ct0: str
    proxy: Optional[str] = ""


class ActionRequest(BaseModel):
    action_type: str  # dm, reply, quote
    message: str


class Template(BaseModel):
    name: str
    content: str
    category: str


# === ROUTES ===

@app.get("/", response_class=HTMLResponse)
async def index():
    html_file = Path(__file__).parent.parent / "static" / "index.html"
    return html_file.read_text()


@app.get("/api/stats")
async def get_stats():
    stats = await db.get_stats()
    stats['training_samples'] = await db.get_training_data_count()
    return stats


@app.get("/api/projects")
async def get_projects():
    projects = await db.get_projects(enabled_only=False)
    return {"projects": projects}


@app.post("/api/projects")
async def create_project(project: Project):
    try:
        await db.add_project(project.name, project.handle, project.keywords)
        return {"success": True, "message": "Project added"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/projects/{handle}")
async def update_project(handle: str, updates: dict = Body(...)):
    try:
        await db.update_project(handle, **updates)
        return {"success": True, "message": "Project updated"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/projects/{handle}")
async def delete_project(handle: str):
    try:
        await db.delete_project(handle)
        return {"success": True, "message": "Project deleted"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/accounts")
async def get_accounts():
    accounts = await db.get_accounts(enabled_only=False)
    for acc in accounts:
        acc['auth_token'] = "***"
        acc['ct0'] = "***"
    return {"accounts": accounts}


@app.post("/api/accounts")
async def create_account(account: Account):
    try:
        await db.add_account(account.handle, account.auth_token, account.ct0, account.proxy)
        return {"success": True, "message": "Account added"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/accounts/{handle}")
async def update_account(handle: str, updates: dict = Body(...)):
    try:
        await db.update_account(handle, **updates)
        return {"success": True, "message": "Account updated"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/accounts/{handle}")
async def delete_account(handle: str):
    try:
        await db.delete_account(handle)
        return {"success": True, "message": "Account deleted"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/issues")
async def get_issues(status: Optional[str] = None, project: Optional[str] = None):
    issues = await db.get_issues(status=status, project_handle=project, limit=200)
    return {"issues": issues}


@app.get("/api/issues/{issue_id}")
async def get_issue(issue_id: int):
    issue = await db.get_issue(issue_id)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    history = await db.get_conversation_history(issue_id)
    issue['conversation'] = history
    return issue


@app.post("/api/issues/{issue_id}/action")
async def perform_action(issue_id: int, action: ActionRequest):
    issue = await db.get_issue(issue_id)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Use AccountManager for smart account rotation
    account = await account_manager.select_account()
    if not account:
        raise HTTPException(status_code=400, detail="No accounts available")

    success = False
    client = TwitterActionClient(account['auth_token'], account['ct0'], account.get('proxy', '') or None)

    try:
        if action.action_type == "dm":
            async with TwitterClient() as twitter:
                user_info = await twitter.get_user_by_handle(issue['tweet_author'])
                if not user_info:
                    raise HTTPException(status_code=400, detail="Could not get user info")

                follows_us = await twitter.check_follow_relationship(
                    issue['tweet_author'], account['handle']
                )
                if not follows_us:
                    raise HTTPException(
                        status_code=400,
                        detail=f"@{issue['tweet_author']} doesn't follow @{account['handle']}. Cannot send DM."
                    )

                user_id = str(user_info.get('id') or user_info.get('userId') or '')
                if not user_id:
                    raise HTTPException(status_code=400, detail="Could not determine user ID")

                success = await client.send_dm(user_id, action.message)

        elif action.action_type == "reply":
            success = await client.reply_to_tweet(issue['tweet_id'], action.message)

        elif action.action_type == "quote":
            success = await client.quote_tweet(issue['tweet_id'], action.message)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    if success:
        await account_manager.record_success(account['id'])
        await db.approve_issue(issue_id, action.action_type, action.message)
        await db.complete_issue(issue_id)

        # Add to training data (approved = relevant)
        clean_text = classifier._clean_text(issue['tweet_text'])
        features = classifier.extract_features(clean_text)
        await db.add_training_data(
            clean_text,
            features,
            issue['issue_type'],
            'user_approved'
        )

        return {"success": True, "message": "Action completed"}
    else:
        raise HTTPException(status_code=500, detail="Action failed — check account credentials")


@app.post("/api/issues/{issue_id}/approve")
async def approve_issue(issue_id: int):
    issue = await db.get_issue(issue_id)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    await db.approve_issue(issue_id, "", "")

    clean_text = classifier._clean_text(issue['tweet_text'])
    features = classifier.extract_features(clean_text)
    await db.add_training_data(
        clean_text,
        features,
        issue['issue_type'],
        'user_approved'
    )

    return {"status": "approved"}


@app.post("/api/issues/{issue_id}/reject")
async def reject_issue(issue_id: int, reason: dict = Body(...)):
    issue = await db.get_issue(issue_id)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    await db.reject_issue(issue_id, reason.get('reason', ''))

    # Rejected issues are NOT added to training data.
    # Rejection means "not the type I want right now", not "this is not a
    # complaint/question". Training only on approvals keeps the AI focused
    # on what you want without suppressing valid future issues.

    return {"success": True, "message": "Issue rejected"}


@app.get("/api/templates")
async def get_templates(category: Optional[str] = None):
    templates = await db.get_templates(category=category)
    return {"templates": templates}


@app.post("/api/templates")
async def create_template(template: Template):
    try:
        await db.add_template(template.name, template.content, template.category)
        return {"success": True, "message": "Template created"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/templates/{template_id}")
async def update_template(template_id: int, updates: dict = Body(...)):
    try:
        await db.update_template(template_id, **updates)
        return {"success": True, "message": "Template updated"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/templates/{template_id}")
async def delete_template(template_id: int):
    try:
        await db.delete_template(template_id)
        return {"success": True, "message": "Template deleted"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/keywords")
async def get_keywords():
    keywords = await db.get_all_keywords_list()
    return {"keywords": keywords}


@app.post("/api/keywords")
async def create_keyword(keyword: dict = Body(...)):
    try:
        keyword_text = keyword.get('keyword', '').strip().lower()
        category = keyword.get('category', '').strip()

        if not keyword_text or not category:
            raise HTTPException(status_code=400, detail="Keyword and category are required")

        success = await db.add_keyword(keyword_text, category)
        if not success:
            raise HTTPException(status_code=400, detail="Keyword already exists")

        await classifier.load_keywords_from_db(db)

        return {"success": True, "message": "Keyword added"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/keywords/{keyword_id}")
async def update_keyword(keyword_id: int, updates: dict = Body(...)):
    try:
        await db.update_keyword(keyword_id, **updates)
        await classifier.load_keywords_from_db(db)
        return {"success": True, "message": "Keyword updated"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/keywords/{keyword_id}")
async def delete_keyword(keyword_id: int):
    try:
        await db.delete_keyword(keyword_id)
        await classifier.load_keywords_from_db(db)
        return {"success": True, "message": "Keyword deleted"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/ai/settings")
async def get_ai_settings():
    return {
        "confidence_threshold": float(await db.get_config("confidence_threshold", "0.5")),
        "retrain_every_polls": int(await db.get_config("retrain_every_polls", "5")),
    }


@app.post("/api/ai/settings")
async def update_ai_settings(settings: dict = Body(...)):
    if "confidence_threshold" in settings:
        val = float(settings["confidence_threshold"])
        if not 0.1 <= val <= 0.9:
            raise HTTPException(status_code=400, detail="Confidence threshold must be between 0.1 and 0.9")
        await db.set_config("confidence_threshold", str(val))
        classifier.confidence_threshold = val

    if "retrain_every_polls" in settings:
        val = int(settings["retrain_every_polls"])
        if not 1 <= val <= 50:
            raise HTTPException(status_code=400, detail="Retrain frequency must be between 1 and 50")
        await db.set_config("retrain_every_polls", str(val))
        if worker:
            worker.retrain_every = val

    return {"success": True, "message": "Settings saved"}


@app.get("/api/ai/status")
async def get_ai_status():
    stats = classifier.get_stats()
    stats['worker_running'] = worker.running if worker else False
    stats['last_poll'] = worker.last_poll if worker else None

    # Per-label training data breakdown
    all_data = await db.get_training_data()
    label_counts: dict = {}
    for row in all_data:
        label_counts[row['label']] = label_counts.get(row['label'], 0) + 1

    stats['training_label_counts'] = label_counts
    stats['training_samples_in_db'] = sum(label_counts.values())
    return stats


@app.delete("/api/issues/resolved")
async def clear_resolved_issues():
    """Delete all approved, rejected, and completed issues."""
    await db.db.execute(
        "DELETE FROM issues WHERE status IN ('approved', 'rejected', 'completed')"
    )
    await db.db.commit()
    return {"success": True, "message": "Resolved issues cleared"}


@app.delete("/api/training-data")
async def clear_training_data():
    """Delete all training data and reset the classifier to keyword-only mode."""
    await db.db.execute("DELETE FROM training_data")
    await db.db.commit()

    # Delete the saved model file
    model_path = Path('./models/classifier.joblib')
    if model_path.exists():
        model_path.unlink()

    # Reset in-memory classifier state
    classifier.is_fitted      = False
    classifier.total_samples  = 0
    classifier.last_retrained = None
    classifier._lr_model      = None

    return {"success": True, "message": f"Training data cleared — AI reset to keyword-only mode"}


@app.post("/api/retrain")
async def retrain_classifier():
    if not worker:
        raise HTTPException(status_code=500, detail="Worker not running")
    success = await worker.retrain_from_feedback()
    if success:
        return {"success": True, "message": "Classifier retrained successfully"}
    return {"success": False, "message": "Not enough training data (need at least 10 approvals per issue type)"}


@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "worker_running": worker.running if worker else False,
        "telegram_connected": telegram_bot is not None,
        "ai_fitted": classifier.is_fitted,
        "last_poll": worker.last_poll if worker else None,
    }


async def initialize_templates():
    templates = await db.get_templates()
    if templates:
        return

    default_templates = [
        {
            "name": "Wallet Issue",
            "content": "Hi @{user}! I see you're having wallet issues. Please DM our support team @{support} with your wallet address and transaction hash. We'll help you ASAP!",
            "category": "complaint"
        },
        {
            "name": "Transaction Stuck",
            "content": "Hi @{user}! For stuck transactions, please check https://support.example.com/stuck-tx or DM @{support} with your tx hash. Our team will investigate!",
            "category": "complaint"
        },
        {
            "name": "How To Guide",
            "content": "Hi @{user}! You can find step-by-step guides at https://docs.example.com. For specific questions, feel free to DM @{support}!",
            "category": "question"
        },
        {
            "name": "General Support",
            "content": "Hi @{user}! Our support team is here to help. Please DM @{support} with details about your issue. Response time: 1-2 hours.",
            "category": "question"
        },
        {
            "name": "Urgent Issue",
            "content": "Hi @{user}! We understand this is urgent. Please DM @{support} immediately with full details. Our team will prioritize your case.",
            "category": "urgent"
        }
    ]

    for tmpl in default_templates:
        try:
            await db.add_template(tmpl['name'], tmpl['content'], tmpl['category'])
        except Exception:
            pass


async def apply_ai_settings():
    """Load persisted AI settings from DB and apply to live objects."""
    threshold = float(await db.get_config("confidence_threshold", "0.5"))
    classifier.confidence_threshold = threshold
    print(f"✓ AI settings loaded — confidence threshold: {threshold}")


async def initialize_keywords():
    """Seed default crypto-specific keywords if the DB has none yet."""
    existing = await db.get_all_keywords_list()
    if existing:
        return  # Already seeded — user manages keywords via dashboard

    seed = (
        [(kw, 'complaint') for kw in COMPLAINT_KEYWORDS] +
        [(kw, 'question')  for kw in QUESTION_KEYWORDS] +
        [(kw, 'urgent')    for kw in URGENT_KEYWORDS] +
        [(kw, 'positive')  for kw in POSITIVE_KEYWORDS]
    )

    count = 0
    for kw, category in seed:
        try:
            await db.add_keyword(kw, category)
            count += 1
        except Exception:
            pass

    print(f"✓ Seeded {count} default keywords into database")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT)
