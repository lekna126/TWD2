import re
import numpy as np
import joblib
from collections import Counter
from datetime import datetime
from pathlib import Path
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import LabelEncoder
from config.settings import MIN_CONFIDENCE_THRESHOLD as DEFAULT_CONFIDENCE_THRESHOLD

# Minimum labeled examples per non-skip class before ML activates
MIN_SAMPLES_PER_CLASS = 5

# Cap skip samples at this multiple of the smallest positive class
SKIP_CAP_MULTIPLIER = 2


class AIClassifier:
    """
    Tweet classifier using sentence-transformers (all-MiniLM-L6-v2) for semantic
    embeddings + LogisticRegression for classification.

    - Works out of the box with keyword rules (no training data needed)
    - ML layer activates once MIN_SAMPLES_PER_CLASS examples exist per class
    - Training data is automatically balanced so reject-heavy data can't bias the model
    - Keyword rules act as final fallback if ML is uncertain
    """

    BASE_MODEL = 'all-MiniLM-L6-v2'   # 22 MB, fast, offline after first download

    def __init__(self, model_dir='./models'):
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(exist_ok=True)
        self.model_path = self.model_dir / 'classifier.joblib'

        # Runtime state
        self.is_fitted       = False
        self.total_samples   = 0
        self.last_retrained  = None
        self.confidence_threshold = DEFAULT_CONFIDENCE_THRESHOLD

        # Sentence transformer — loaded lazily on first use (download once, cache forever)
        self._embedder = None

        # LogisticRegression trained on top of embeddings
        self._lr_model       = None
        self._label_encoder  = LabelEncoder()

        # Dynamic keywords loaded from DB
        self.complaint_keywords = []
        self.question_keywords  = []
        self.urgent_keywords    = []
        self.positive_keywords  = []

        # Try to load a previously saved model
        if self.model_path.exists():
            try:
                saved = joblib.load(self.model_path)
                self._lr_model      = saved['lr_model']
                self._label_encoder = saved['label_encoder']
                self.total_samples  = saved.get('total_samples', 0)
                self.last_retrained = saved.get('last_retrained')
                self.is_fitted      = True
                print(f"✓ Loaded classifier ({self.total_samples} samples) from {self.model_path}")
            except Exception as e:
                print(f"! Could not load classifier ({e}) — starting fresh")
        else:
            print("✓ No saved classifier found — using keyword-only mode until trained")

    # ── Embedder ──────────────────────────────────────────────────────────────

    def _load_embedder(self):
        """Lazy-load sentence transformer. Downloads ~22 MB on first call, then cached."""
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer
            print(f"Loading sentence transformer '{self.BASE_MODEL}' (downloads once)…")
            self._embedder = SentenceTransformer(self.BASE_MODEL)
            print("✓ Sentence transformer ready")
        return self._embedder

    def _embed(self, texts: list) -> np.ndarray:
        return self._load_embedder().encode(texts, batch_size=32, show_progress_bar=False)

    # ── Text cleaning ─────────────────────────────────────────────────────────

    def _clean_text(self, text: str) -> str:
        """Strip @handles, URLs and extra whitespace before classification."""
        text = re.sub(r'@\w+',  '', text)
        text = re.sub(r'http\S+', '', text)
        text = re.sub(r'\s+',    ' ', text).strip()
        return text

    # ── Keyword helpers ───────────────────────────────────────────────────────

    async def load_keywords_from_db(self, db):
        kw = await db.get_keywords(enabled_only=True)
        self.complaint_keywords = kw.get('complaint', [])
        self.question_keywords  = kw.get('question',  [])
        self.urgent_keywords    = kw.get('urgent',    [])
        self.positive_keywords  = kw.get('positive',  [])
        print(f"✓ Keywords loaded: {len(self.complaint_keywords)} complaint, "
              f"{len(self.question_keywords)} question, {len(self.urgent_keywords)} urgent")

    def extract_features(self, text: str) -> dict:
        t = text.lower()
        return {
            'has_complaint':    any(kw in t for kw in self.complaint_keywords),
            'has_question':     any(kw in t for kw in self.question_keywords),
            'has_urgent':       any(kw in t for kw in self.urgent_keywords),
            'has_positive':     any(kw in t for kw in self.positive_keywords),
            'has_question_mark': '?' in text,
            'length':           len(text),
            'word_count':       len(text.split()),
            'complaint_count':  sum(1 for kw in self.complaint_keywords if kw in t),
            'question_count':   sum(1 for kw in self.question_keywords  if kw in t),
        }

    def _keyword_classify(self, features: dict) -> tuple[str, float]:
        """Pure keyword fallback — always available, never biased."""
        if features['has_urgent']:
            return 'urgent',    0.70
        if features['has_complaint']:
            return 'complaint', 0.60
        if features['has_question'] or features['has_question_mark']:
            return 'question',  0.60
        return 'skip', 0.50

    # ── Classification ────────────────────────────────────────────────────────

    def classify(self, text: str) -> tuple[str, float, dict]:
        if not text or len(text.strip()) < 5:
            return 'skip', 0.0, {}

        text     = self._clean_text(text)
        if not text or len(text.strip()) < 5:
            return 'skip', 0.0, {}

        features = self.extract_features(text)

        # Hard-skip purely positive content with no support signals
        if (features['has_positive']
                and not features['has_complaint']
                and not features['has_question']
                and not features['has_urgent']
                and not features['has_question_mark']):
            return 'skip', 1.0, features

        # ── ML layer ──────────────────────────────────────────────────────────
        if self.is_fitted and self._lr_model is not None:
            try:
                embedding  = self._embed([text])
                probs      = self._lr_model.predict_proba(embedding)[0]
                classes    = self._label_encoder.classes_
                top_idx    = int(np.argmax(probs))
                ml_label   = classes[top_idx]
                ml_conf    = float(probs[top_idx])

                # ML is confident and says it's an actionable type → trust it
                if ml_conf >= self.confidence_threshold and ml_label != 'skip':
                    return ml_label, ml_conf, features

                # ML says skip OR is uncertain → let keywords have the final say
                kw_label, kw_conf = self._keyword_classify(features)
                if kw_label != 'skip':
                    return kw_label, kw_conf, features

                # Both agree: skip
                return 'skip', ml_conf, features

            except Exception as e:
                print(f"! ML classify error: {e} — falling back to keywords")

        # ── Keyword-only fallback ──────────────────────────────────────────────
        kw_label, kw_conf = self._keyword_classify(features)
        return kw_label, kw_conf, features

    # ── Training ──────────────────────────────────────────────────────────────

    def retrain(self, texts: list, labels: list) -> bool:
        if len(texts) < 5:
            print(f"! Need at least 5 samples to retrain (have {len(texts)})")
            return False

        counts = Counter(labels)
        print(f"Training data distribution: {dict(counts)}")

        # Require MIN_SAMPLES_PER_CLASS for every non-skip class present
        non_skip = [l for l in counts if l != 'skip']
        if non_skip:
            min_non_skip = min(counts[l] for l in non_skip)
            if min_non_skip < MIN_SAMPLES_PER_CLASS:
                print(
                    f"! Need at least {MIN_SAMPLES_PER_CLASS} samples per class "
                    f"(smallest non-skip class has {min_non_skip}) — "
                    f"staying on keyword-only mode"
                )
                return False

        # Balance: cap skip samples so they can't drown out positive classes
        if non_skip:
            skip_cap = min(counts[l] for l in non_skip) * SKIP_CAP_MULTIPLIER
            balanced_texts, balanced_labels, skip_seen = [], [], 0
            for t, l in zip(texts, labels):
                if l == 'skip':
                    if skip_seen < skip_cap:
                        balanced_texts.append(t)
                        balanced_labels.append(l)
                        skip_seen += 1
                else:
                    balanced_texts.append(t)
                    balanced_labels.append(l)
            texts, labels = balanced_texts, balanced_labels
            print(f"Balanced: {len(texts)} samples (skip capped at {skip_cap})")

        try:
            print("Generating embeddings for training data…")
            embeddings = self._embed(texts)

            self._label_encoder.fit(labels)
            encoded = self._label_encoder.transform(labels)

            # Fresh model each retrain — class_weight='balanced' handles any remaining imbalance
            self._lr_model = LogisticRegression(
                max_iter=1000,
                class_weight='balanced',
                C=1.0,
                solver='lbfgs',
                multi_class='multinomial',
            )
            self._lr_model.fit(embeddings, encoded)

            self.is_fitted      = True
            self.total_samples  = len(texts)
            self.last_retrained = datetime.now().isoformat()
            self.save_model()
            print(f"✓ Retrained with {len(texts)} samples — ML now active")
            return True

        except Exception as e:
            print(f"! Failed to retrain: {e}")
            return False

    def incremental_train(self, text: str, label: str):
        """Placeholder — actual retraining happens in batch via retrain_from_feedback."""
        print(f"✓ Logged training example: {label}")

    def save_model(self):
        try:
            joblib.dump({
                'lr_model':      self._lr_model,
                'label_encoder': self._label_encoder,
                'total_samples': self.total_samples,
                'last_retrained': self.last_retrained,
            }, self.model_path)
            print(f"✓ Saved classifier to {self.model_path}")
        except Exception as e:
            print(f"! Failed to save model: {e}")

    # ── Stats ─────────────────────────────────────────────────────────────────

    def get_stats(self) -> dict:
        return {
            'is_fitted':           self.is_fitted,
            'total_samples':       self.total_samples,
            'last_retrained':      self.last_retrained,
            'model_exists':        self.model_path.exists(),
            'confidence_threshold': self.confidence_threshold,
            'model_type':          'sentence-transformers + LogisticRegression',
            'base_model':          self.BASE_MODEL,
            'min_samples_per_class': MIN_SAMPLES_PER_CLASS,
            'keyword_counts': {
                'complaint': len(self.complaint_keywords),
                'question':  len(self.question_keywords),
                'urgent':    len(self.urgent_keywords),
                'positive':  len(self.positive_keywords),
            },
        }
