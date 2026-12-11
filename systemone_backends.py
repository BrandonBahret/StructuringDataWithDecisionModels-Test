"""
systemone_backends.py - one System One interface over three very different engines.

Every backend exposes exactly one method:

    backend.ask(state: str, questions: dict) -> {question_name: {label: probability}}

`questions` is the Ollama System One shape ({"type": "choice", "instructions": ..., "criteria": {...}}).
Each backend adapts that to its engine:

  ollama   any model served by Ollama's System One endpoint (nimble, d3:2b, ...)  -> client.systemone()
  gemma    EmbeddingGemma 2 via your gemma_systemone.py (same interface, different class)
  gemini   Gemini Decision 1 via google-genai (client.decisions.create), with rate limiting
  mediapipe  Google's official MediaPipe DecisionMaker running a .litertlm model on-device

get_backend(model) picks the engine from the model name:

  "embeddinggemma2" / "google/embeddinggemma-2" / anything containing "embeddinggemma"  -> gemma
  "gemini-decision-1" / anything starting with "gemini"                               -> gemini
  anything ending in ".litertlm" (checked FIRST, so embeddinggemma-*.litertlm lands here) -> mediapipe
  everything else                                                                     -> ollama
  Force one with a prefix: "ollama:embeddinggemma", "gemma:...", "gemini:...", "mediapipe:...".

Per-engine options (temperature, device, rate limits...) go through configure(), or env vars
(GEMINI_RPM / GEMINI_TPM / GEMINI_RPD for the Gemini limiter).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from typing import Dict, Optional

Probs = Dict[str, float]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Backend:
    kind = "base"
    max_questions = 64          # questions per request the engine accepts
    max_workers = 64            # hard cap on useful parallelism
    shared_state_ok = True      # False: engine compares ONE state vector to criteria, so many
                                #        questions about one shared state cannot be told apart

    def __init__(self, model: str, host: Optional[str] = None):
        self.model = model
        self.host = host

    def ask(self, state: str, questions: dict) -> Dict[str, Probs]:
        raise NotImplementedError


# ------------------------------------------------------------------------- Ollama
class OllamaBackend(Backend):
    kind = "ollama"
    max_questions = 64

    def __init__(self, model: str, host: Optional[str] = None, retries: int = 2):
        super().__init__(model, host)
        import ollama
        self.client = ollama.Client(host=host) if host else ollama
        self.retries = retries

    def ask(self, state, questions):
        err = None
        for attempt in range(self.retries + 1):
            try:
                systemone = getattr(self.client, "systemone", None)
                if systemone:
                    resp = systemone(model=self.model, state=state, questions=questions)
                    answers = resp.answers
                    return {n: dict(a.probabilities) for n, a in answers.items()}
                # Ollama's REST endpoint may be available before the Python SDK exposes it.
                request = urllib.request.Request(
                    f"{(self.host or 'http://localhost:11434').rstrip('/')}/v1/systemone",
                    data=json.dumps({"model": self.model, "state": state, "questions": questions}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(request, timeout=120) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                return {n: dict(a["probabilities"]) for n, a in payload["answers"].items()}
            except Exception as e:                     # transient server errors
                err = e
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"ollama systemone request failed: {err}")


# -------------------------------------------------------------------------- Gemma
_GEMMA_ALIASES = {"embeddinggemma2": "google/embeddinggemma-2",
                  "googleembeddinggemma2": "google/embeddinggemma-2"}


class GemmaBackend(Backend):
    """Wraps gemma_systemone.GemmaSystemOne. It already speaks the same questions dict; the only
    patch is memoising criteria embeddings, which are identical for every gap in 'marker' mode."""
    kind = "gemma"
    max_questions = 10 ** 6
    max_workers = 1                 # one local model instance; keep calls serial
    shared_state_ok = False

    def __init__(self, model: str, host: Optional[str] = None, temperature: float = 0.01,
                 device: Optional[str] = None, engine: str = "sentence_transformers",
                 truncate_dim: Optional[int] = None):
        super().__init__(model, host)
        from gemma_systemone import GemmaSystemOne
        kw = dict(model=model, temperature=temperature, truncate_dim=truncate_dim, backend=engine)
        if engine == "sentence_transformers":
            kw["model"] = _GEMMA_ALIASES.get(_norm(model), model)
            if device:
                kw["device"] = device
        else:
            kw["ollama_host"] = host
        self.s1 = GemmaSystemOne(**kw)
        self.lock = threading.Lock()

        orig, memo = self.s1._encode_criteria, {}

        def cached(texts):
            key = tuple(texts)
            if key not in memo:
                if len(memo) > 4096:
                    memo.clear()
                memo[key] = orig(texts)
            return memo[key]

        self.s1._encode_criteria = cached

    def ask(self, state, questions):
        with self.lock:
            resp = self.s1.systemone(state=state, questions=questions)
        return {n: dict(a.probabilities) for n, a in resp.answers.items()}


# ------------------------------------------------------------------------- Gemini
class RateLimiter:
    """Sliding 60 s window over requests and (estimated, then corrected) input tokens.
    Defaults ~80% of the free-tier Gemini Decision 1 quota (200 RPM / 50K TPM / 10K RPD);
    override with GEMINI_RPM, GEMINI_TPM, GEMINI_RPD. Daily count persists in .gemini_rpd.json."""

    def __init__(self, rpm=None, tpm=None, rpd=None, clock=time.monotonic, sleep=time.sleep,
                 rpd_file=".gemini_rpd.json"):
        self.rpm = rpm or int(os.environ.get("GEMINI_RPM", 180))
        self.tpm = tpm or int(os.environ.get("GEMINI_TPM", 45_000))
        self.rpd = rpd or int(os.environ.get("GEMINI_RPD", 8_000))
        self.clock, self.sleep, self.rpd_file = clock, sleep, rpd_file
        self.win = deque()                       # [t, tokens]
        self.lock = threading.Lock()
        self.waited = 0.0

    def _day(self, bump=0):
        if not self.rpd_file:
            return 0
        today = time.strftime("%Y-%m-%d", time.gmtime())
        try:
            d = json.load(open(self.rpd_file))
        except Exception:
            d = {}
        if d.get("day") != today:
            d = {"day": today, "n": 0}
        d["n"] += bump
        if bump:
            json.dump(d, open(self.rpd_file, "w"))
        return d["n"]

    def acquire(self, est_tokens: int) -> list:
        if est_tokens > self.tpm:
            raise RuntimeError(f"one request (~{est_tokens} tokens) exceeds the TPM budget {self.tpm}")
        while True:
            with self.lock:
                now = self.clock()
                while self.win and now - self.win[0][0] >= 60:
                    self.win.popleft()
                used = sum(t for _, t in self.win)
                if len(self.win) < self.rpm and used + est_tokens <= self.tpm:
                    if self._day() >= self.rpd:
                        raise RuntimeError(f"daily request budget ({self.rpd}) reached; resume tomorrow (cache is kept)")
                    self._day(1)
                    entry = [now, est_tokens]
                    self.win.append(entry)
                    return entry
                wait = max(0.05, 60 - (now - self.win[0][0]) + 0.05)
            self.waited += wait
            self.sleep(wait)

    def correct(self, entry: list, actual_tokens: Optional[int]):
        if actual_tokens:
            with self.lock:
                entry[1] = actual_tokens


def _estimate_tokens(state: str, questions: dict) -> int:
    n = len(state)
    for q in questions.values():
        n += len(q.get("instructions", "")) + sum(len(k) + len(v) for k, v in q["criteria"].items())
    return int(n / 3.5) + 50                      # deliberately pessimistic vs ~4 chars/token


def _field(obj, name):
    v = getattr(obj, name, None)
    return obj.get(name) if v is None and isinstance(obj, dict) else v


class GeminiBackend(Backend):
    kind = "gemini"
    max_questions = 1000

    def __init__(self, model: str, host: Optional[str] = None, retries: int = 6,
                 limiter: Optional[RateLimiter] = None):
        super().__init__(model, host)
        from google import genai
        opts = {"api_version": "v1beta"}
        if host:
            opts["base_url"] = host
        self.client = genai.Client(http_options=opts)         # reads GEMINI_API_KEY
        self.retries = retries
        self.limiter = limiter or RateLimiter()

    def ask(self, state, questions):
        err, est = None, _estimate_tokens(state, questions)
        for attempt in range(self.retries + 1):
            entry = self.limiter.acquire(est)
            try:
                resp = self.client.decisions.create(model=self.model, input=state, questions=questions)
                self.limiter.correct(entry, _field(_field(resp, "usage") or {}, "total_input_tokens"))
                return {n: dict(_field(a, "probabilities")) for n, a in resp.answers.items()}
            except Exception as e:
                err = e
                quota = any(m in str(e) for m in ("429", "RESOURCE_EXHAUSTED", "quota"))
                time.sleep(30.0 if quota else min(10.0, 1.0 * 2 ** attempt))
        raise RuntimeError(f"gemini decisions request failed: {err}")


# ----------------------------------------------------------------------- MediaPipe
def _resolve_litert(model: str, model_dir: Optional[str]) -> str:
    """'embeddinggemma-2-text-270m.litertlm' (or without the extension, or a full path) -> real path."""
    if os.path.isfile(model):
        return model
    base = model_dir or os.environ.get("MEDIAPIPE_MODEL_DIR") or "."
    tried = []
    bases = [base]
    if not model_dir and not os.environ.get("MEDIAPIPE_MODEL_DIR"):
        bases.append(os.path.dirname(os.path.abspath(__file__)))
    for root in bases:
        for cand in (model, model + ".litertlm"):
            path = os.path.join(root, cand)
            tried.append(path)
            if os.path.isfile(path):
                return path
    raise FileNotFoundError(f"model file not found; tried {tried}. "
                            f"Pass a full path, or set MEDIAPIPE_MODEL_DIR / --mp-dir.")


def _get(obj, name):
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _softmax(vals, temperature):
    import math
    m = max(vals)
    e = [math.exp((v - m) / max(temperature, 1e-6)) for v in vals]
    z = sum(e)
    return [x / z for x in e]


def _extract_probs(res, labels, temperature: float = 0.05) -> Probs:
    """Turn whatever DecisionMaker.evaluate_choice returned into {label: probability}.

    The result type isn't something this wrapper can see ahead of time, so it accepts the plausible
    shapes: an object/dict with probabilities|probs|scores|distribution that is a {label: x} dict, a list
    of numbers in criteria order, or a list of items carrying (category_name|label|name, score|probability).
    Raw similarities/logits (negative or not summing to 1) are softmaxed with `temperature`."""
    raw = None
    for attr in ("probabilities", "probs", "scores", "distribution"):
        raw = _get(res, attr)
        if raw is not None:
            break
    if raw is None and isinstance(res, dict):
        raw = res
    if raw is None:
        names = [a for a in dir(res) if not a.startswith("_")]
        raise RuntimeError(f"cannot find probabilities in DecisionMaker result {res!r}; attributes: {names}. "
                           f"Run mediapipe_probe.py and adapt _extract_probs.")

    if isinstance(raw, dict):
        d = {str(k): float(v) for k, v in raw.items()}
    else:
        seq = list(raw)
        if seq and all(isinstance(x, (int, float)) or hasattr(x, "__float__") and not hasattr(x, "score")
                       for x in seq):
            if len(seq) != len(labels):
                raise RuntimeError(f"got {len(seq)} scores for {len(labels)} criteria")
            d = {lbl: float(x) for lbl, x in zip(labels, seq)}
        else:
            d = {}
            for x in seq:
                name = next((_get(x, a) for a in ("category_name", "label", "name", "key") if _get(x, a) is not None), None)
                val = next((_get(x, a) for a in ("score", "probability", "prob", "value") if _get(x, a) is not None), None)
                if name is None or val is None:
                    raise RuntimeError(f"unrecognised score item {x!r}")
                d[str(name)] = float(val)
    missing = [l for l in labels if l not in d]
    if missing:
        raise RuntimeError(f"result lacks labels {missing}; has {list(d)}")
    d = {l: d[l] for l in labels}
    vals = list(d.values())
    if min(vals) < 0 or abs(sum(vals) - 1.0) > 1e-3:
        d = dict(zip(labels, _softmax(vals, temperature)))
    return d


class MediaPipeBackend(Backend):
    """Google's official MediaPipe DecisionMaker (mp.tasks.decision, mediapipe >= 1.0) on a .litertlm model.

    The questions dict maps straight onto ChoiceQuestion(criteria=..., instructions=...). One question
    object per distinct criteria set is built and prewarmed once, then reused for every gap.

    Options (configure("mediapipe", ...), or the --mp-* flags of benchmark_generic / run_models):
      model_dir          folder with the .litertlm files (or env MEDIAPIPE_MODEL_DIR)
      normalize_prior    ChoiceQuestion.normalize_prior (default True, as in Google's example)
      prepend_instructions  False: pass instructions via ChoiceQuestion.instructions (native).
                         True: glue them in front of every criterion text (what gemma_systemone does).
      temperature        ChoiceQuestion.temperature if given (also the softmax temperature should a
                         model return raw similarities)
      prefix             text put in front of every state (default none)
      max_num_tokens     DecisionMakerOptions.max_num_tokens (default: 4096 for Gemma 4, 512 otherwise)"""
    kind = "mediapipe"
    max_questions = 10 ** 6
    max_workers = 1                  # one on-device model; keep calls serial
    shared_state_ok = False          # a state is compared to criteria; 'shared' windows carry no per-gap signal

    def __init__(self, model: str, host: Optional[str] = None, model_dir: Optional[str] = None,
                 prefix: Optional[str] = None, normalize_prior: Optional[bool] = None,
                 prepend_instructions: bool = False, max_num_tokens: Optional[int] = None,
                 temperature: Optional[float] = None):
        super().__init__(model, host)
        try:
            import mediapipe as mp
            decision = mp.tasks.decision
        except (ImportError, AttributeError) as e:
            raise RuntimeError(
                "this mediapipe has no mp.tasks.decision. The Decision task ships in mediapipe 1.x "
                "(0.10.x does not have it): pip install -U \"mediapipe>=1.0\"") from e
        self.path = _resolve_litert(model, model_dir)
        if max_num_tokens is None:        # Gemma 4 is a decoder; Google's examples use 4096 for it, 512 for EmbeddingGemma
            max_num_tokens = 4096 if "gemma4" in _norm(os.path.basename(model)) else 512
        self.max_num_tokens = max_num_tokens
        self.prefix = prefix if prefix is not None else os.environ.get("MEDIAPIPE_PREFIX", "")
        if normalize_prior is None:
            normalize_prior = os.environ.get("MEDIAPIPE_NORMALIZE_PRIOR", "1") not in ("0", "false", "no")
        self.normalize_prior, self.prepend_instructions = normalize_prior, prepend_instructions
        self.temperature = temperature
        self._decision = decision
        self.maker = decision.DecisionMaker.create_from_options(decision.DecisionMakerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=self.path), max_num_tokens=max_num_tokens))
        self.lock = threading.Lock()
        self._questions: dict = {}
        import atexit
        atexit.register(self.close)

    def close(self):
        maker, self.maker = getattr(self, "maker", None), None
        if maker is not None:
            maker.close()

    def _question(self, spec: dict):
        crit = spec["criteria"]
        instr = spec.get("instructions", "").strip()
        key = (instr, tuple(crit.items()))
        if key not in self._questions:
            kw = {"normalize_prior": self.normalize_prior}
            if self.temperature is not None:
                kw["temperature"] = self.temperature
            if self.prepend_instructions:
                kw["criteria"] = {k: (f"{instr} {v}".strip() if instr else str(v)) for k, v in crit.items()}
            else:
                kw["criteria"], kw["instructions"] = dict(crit), instr
            q = self._decision.ChoiceQuestion(**kw)
            self.maker.prewarm(q)
            self._questions[key] = q
        return self._questions[key]

    def ask(self, state, questions):
        out: Dict[str, Probs] = {}
        with self.lock:
            for name, spec in questions.items():
                if spec.get("type", "choice") != "choice":
                    raise ValueError("mediapipe backend only supports choice questions")
                res = self.maker.evaluate_choice(self.prefix + state, self._question(spec))
                out[name] = _extract_probs(res, list(spec["criteria"]), self.temperature or 0.05)
        return out


# ------------------------------------------------------------------------ registry
_KINDS = {"ollama": OllamaBackend, "gemma": GemmaBackend, "gemini": GeminiBackend,
          "mediapipe": MediaPipeBackend}
_OPTIONS: Dict[str, dict] = {k: {} for k in _KINDS}
_CACHE: dict = {}
_LOCK = threading.Lock()


def configure(kind: str, **options) -> None:
    """Set constructor options for an engine, e.g. configure("gemma", temperature=0.02, device="cuda").
    Call before the first request; clears cached instances of that engine."""
    if kind not in _KINDS:
        raise ValueError(f"kind must be one of {list(_KINDS)}")
    with _LOCK:
        _OPTIONS[kind].update(options)
        for k in [k for k in _CACHE if k[0] == kind]:
            del _CACHE[k]


def detect(model: str):
    """-> (kind, model_name_without_prefix)"""
    if ":" in model:
        head, rest = model.split(":", 1)
        if head in _KINDS:
            return head, rest
    if model.lower().endswith(".litertlm"):          # before the embeddinggemma check below
        return "mediapipe", model
    n = _norm(model)
    if "embeddinggemma" in n:
        bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), "embeddinggemma-2-740m.litertlm")
        if os.path.isfile(bundled):
            return "mediapipe", bundled
        return "gemma", model
    if n.startswith("gemini"):
        return "gemini", model
    return "ollama", model


def get_backend(model: str, host: Optional[str] = None) -> Backend:
    kind, name = detect(model)
    key = (kind, name, host)
    with _LOCK:
        if key not in _CACHE:
            _CACHE[key] = _KINDS[kind](name, host, **_OPTIONS[kind])
        return _CACHE[key]
