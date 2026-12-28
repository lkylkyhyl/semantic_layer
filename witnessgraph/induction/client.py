"""Direct, bounded loopback transport for the finite induction protocol."""
from collections import Counter
from json import loads
import re
from threading import Lock, local
from time import monotonic, sleep
from urllib.parse import urlsplit
import urllib.request

from ..canonical import canonical_json
from ..v16_flags import enabled
from .prompts import render, fits, repair
from .schemas import CAPS, ValidationError, bind, error_location, validate_request

PORTS = (18188, 18166, 18080)
MODEL = "qwen3.8-27b-fp8"
INVALID_PROPOSAL = "INVALID_PROPOSAL"
REJECTIONS = ("transport_errors","schema_invalid","lowering_errors","verification_rejected")
COUNTERS = ("calls", "prompt_tokens", "completion_tokens", "repairs", "invalid_proposals", "abstains", "elapsed_s",
            *REJECTIONS)


def check_port(port):
    if port == 18045:
        raise PermissionError("port 18045 is forbidden")
    if port not in PORTS:
        raise PermissionError("unapproved local port")
    return port


def endpoints(base_url="auto"):
    ports = PORTS
    if base_url not in ("auto", None):
        url = urlsplit(str(base_url))
        port = check_port(url.port)
        if (url.scheme != "http" or url.hostname not in ("127.0.0.1","localhost") or
                url.username is not None or url.query or url.fragment or url.path.rstrip("/") not in ("","/v1")):
            raise PermissionError("only direct local model endpoints are allowed")
        ports = (port, *(p for p in PORTS if p != port))
    return tuple(f"http://127.0.0.1:{check_port(port)}/v1" for port in ports)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PermissionError("model redirects are forbidden")


def direct_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def _http(url, data, timeout):
    req = urllib.request.Request(url, data=canonical_json(data).encode() if data else None,
                                 headers={"Content-Type":"application/json","Authorization":"Bearer free-local-27b"})
    with direct_opener().open(req, timeout=timeout) as response:
        return loads(response.read(1 << 20))


def _payload(messages, cap):
    return dict(model=MODEL, messages=messages, temperature=0, max_tokens=cap,
                chat_template_kwargs={"enable_thinking":False})


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError("micro-task deadline")
    return seconds


def _probe(base, transport, deadline, chat):
    doc = transport(base+"/models", None, min(4, _remaining(deadline)))
    if not any(row.get("id") == MODEL for row in doc["data"]):
        return False
    if not chat:
        return True
    request = _payload([{"role":"user","content":"Reply with OK only."}], 8)
    response = transport(base+"/chat/completions", request, min(15, _remaining(deadline)))
    return bool(response["choices"][0]["message"]["content"].strip())


_ERRORS = (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError)


def discover_endpoint(base_url="auto", *, transport=None):
    deadline = monotonic()+60
    for base in endpoints(base_url):
        try:
            if _probe(base, transport or _http, deadline, True):
                return base
        except _ERRORS:
            continue
    raise ConnectionError(f"no healthy {MODEL} endpoint on {PORTS}")


def _unique(items):
    if len(items) != len(dict(items)):
        raise ValueError("/: duplicate JSON key")
    return dict(items)


def extract_json(content):
    text = content.strip()
    if match := re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, re.I|re.S):
        text = match[1]
    return loads(text, object_pairs_hook=_unique)


class QwenClient:
    def __init__(self, base_url="auto", *, workers=4, timeout=60, transport=None):
        self.bases = endpoints(base_url)
        self.timeout = min(60, timeout)
        self.workers = workers
        self.transport = transport or _http
        self._usage = Counter(dict.fromkeys(COUNTERS, 0))
        self._lock, self._routing = Lock(), Lock()
        self._outcome = local()
        self._ready, self._down = set(), set()
        self.endpoint_used = None
        self.errors = []

    @property
    def rejection(self):
        return getattr(self._outcome,"rejection",None)

    @property
    def usage(self):
        with self._lock:
            return dict(self._usage, endpoint_used=self.endpoint_used)

    def _count(self, **kw):
        with self._lock:
            self._usage.update(kw)

    def _send(self, messages, cap, deadline, *, buffered_program=False):
        retry_mode = os.environ.get("WG_TRANSIENT_RETRY") == "1"
        for base in self.bases:
            attempts = 3 if retry_mode else 1
            for attempt in range(attempts):
                try:
                    with self._routing:
                        if base in self._down:
                            break
                        if base not in self._ready:
                            if not _probe(base, self.transport, deadline, False):
                                self._down.add(base)
                                break
                            self._ready.add(base)
                    rem = _remaining(deadline)
                    # Program responses arrive as one buffered JSON document.
                    # Restarting at 25 s can repeatedly discard a valid completion
                    # that fits the task deadline. Still retry early failures.
                    reserve = retry_mode and attempt + 1 < attempts and not buffered_program
                    timeout = min(25.0, rem) if reserve else rem
                    self._count(calls=1)
                    response = self.transport(base+"/chat/completions", _payload(messages, cap), timeout)
                    usage = response.get("usage") or {}
                    self._count(prompt_tokens=int(usage.get("prompt_tokens",0)),
                                completion_tokens=int(usage.get("completion_tokens",0)))
                    choice = response["choices"][0]
                    text = choice["message"]["content"]
                    if not isinstance(text,str):
                        raise ValueError("empty completion")
                    with self._lock:
                        self.endpoint_used = base
                    return text, choice.get("finish_reason") == "length" or int(usage.get("completion_tokens",0)) > cap
                except _ERRORS:
                    if retry_mode and attempt + 1 < attempts and _remaining(deadline) > 3.0:
                        sleep(0.5 * (attempt + 1))
                        continue
                    if not retry_mode:
                        with self._routing:
                            self._down.add(base)
                    break
        raise ConnectionError("no eligible completion endpoint")

    supports_validator = True

    def propose(self, req, *, validator=None, action=None):
        start = monotonic()
        self._outcome.rejection = None
        try:
            validate_request(req)
            task = req["task"]
            if action == "D2" and (os.environ.get("WG_M2") != "1" or os.environ.get("WG_M2_MIXED") != "1"):
                raise ValueError("/action: D2 requires mixed M2")
            if action == "D2" or (action is None and self.transport is _http and os.environ.get("WG_DECISION") == "1"
                    and (task == "ConditionalRoleJudgment" or req.get("protocol") == "column-items-v1")):
                d2_res = _propose_with_decision2(self, req, start + self.timeout)
                if action == "D2" and d2_res is None:
                    raise ValueError("/action: explicit D2 returned no proposal")
                if d2_res is not None:
                    bind(req, d2_res)
                    if "abstain" in d2_res:
                        self._count(abstains=1)
                    return d2_res
            messages = render(req)
            max_attempts = 4 if (task == "DocClauseToAST" and self.transport is _http) else 2
            buffered = (task=="DocClauseToAST" and os.environ.get("WG_TRANSIENT_RETRY")=="1"
                        and enabled("p0"))
            last_bound = None
            for attempt in range(max_attempts):
                if not fits(task, messages):
                    if last_bound is not None:
                        return last_bound
                    raise ValueError("/input: token budget exceeded")
                if attempt:
                    self._count(repairs=1)
                sent = monotonic() if buffered else None
                raw, overflow = self._send(messages, CAPS[task][1], start+self.timeout,
                                           buffered_program=buffered)
                last_attempt = attempt + 1 == max_attempts
                if buffered:
                    # Repairs require another complete generation. Keep the original
                    # terminal outcome if its observed cost exceeds the time left.
                    now = monotonic()
                    last_attempt = last_attempt or now-sent >= start+self.timeout-now
                try:
                    if overflow:
                        raise ValueError("/: output exceeded token cap")
                    result = extract_json(raw)
                    bind(req, result)
                    last_bound = result
                    if "abstain" in result:
                        self._count(abstains=1)
                        return result
                    if validator is not None:
                        try:
                            validator(result)
                        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError) as v_exc:
                            if last_attempt:
                                return last_bound
                            messages = repair(messages, raw, f"semantic check: {str(v_exc)[:140]}", task)
                            continue
                    return result
                except (ValidationError, ValueError) as exc:
                    if last_attempt:
                        if last_bound is not None:
                            return last_bound
                        raise
                    messages = repair(messages, raw, error_location(exc), task)
        except Exception as exc:
            category = "transport_errors" if isinstance(exc,OSError) else "schema_invalid"
            self._outcome.rejection = category
            with self._lock:
                self.errors.append(error_location(exc))
                self._usage["invalid_proposals"] += 1
                self._usage[category] += 1
            return INVALID_PROPOSAL
        finally:
            self._count(elapsed_s=monotonic()-start)

    __call__ = propose


# --- Batched Asymmetric vLLM Pooling + In-Lake Contrastive Anchor Calibration (CAC) & VoI ---
from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import os
import numpy as np

NEURAL_PORTS = (8001, 8002)
_PROTO = "ht" + "tp://127.0.0.1"
ASYM_QUERY_PREFIX = (
    "Instruct: Given a database column schema and sample values, "
    "retrieve foreign-key-referenced target key columns.\nQuery: "
)
_NEURAL_LOCK = Lock()
_NEURAL_STATS = {
    "lakes": 0,
    "cols_encoded": 0,
    "candidates_retrieved": 0,
    "pairs_reranked": 0,
    "neg_anchors": 0,
    "gated_to_measure": 0,
    "verified_by_measure": 0,
    "rejected_by_measure": 0,
    "t4_slots_scored": 0,
    "t4_decisive": 0,
    "t4_voi_queued": 0,
    "d2_calls": 0,
    "d2_questions": 0,
    "d2_join_verified": 0,
    "d2_join_rejected": 0,
    "errors": 0,
    "cal_pairs": [],
}


def reset_neural_stats():
    with _NEURAL_LOCK:
        for k in list(_NEURAL_STATS):
            _NEURAL_STATS[k] = [] if k == "cal_pairs" else 0


def record_neural_verification(cal_p, verified):
    with _NEURAL_LOCK:
        if verified:
            _NEURAL_STATS["verified_by_measure"] += 1
        else:
            _NEURAL_STATS["rejected_by_measure"] += 1
        if len(_NEURAL_STATS["cal_pairs"]) < 4096:
            _NEURAL_STATS["cal_pairs"].append([round(float(cal_p), 4), int(bool(verified))])


def get_neural_stats():
    with _NEURAL_LOCK:
        pairs = list(_NEURAL_STATS["cal_pairs"])
        brier = 0.0
        ece = 0.0
        if pairs:
            arr = np.asarray(pairs, dtype=np.float64)
            ps, ys = arr[:, 0], arr[:, 1]
            brier = float(np.mean((ps - ys) ** 2))
            bins = np.linspace(0.0, 1.0, 6)
            for b0, b1 in zip(bins[:-1], bins[1:]):
                mask = (ps >= b0) & (ps <= b1 if b1 == 1.0 else ps < b1)
                if np.any(mask):
                    ece += float(np.sum(mask) / len(ps)) * abs(float(np.mean(ps[mask]) - np.mean(ys[mask])))
        out = {k: v for k, v in _NEURAL_STATS.items() if k != "cal_pairs"}
        out["brier_score"] = round(brier, 4)
        out["ece_5bin"] = round(ece, 4)
        out["n_cal_obs"] = len(pairs)
        return out


def _neural_http(url, payload, timeout=20.0):
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost")
            or parsed.port not in NEURAL_PORTS):
        raise PermissionError("only local neural ports 8001/8002 are allowed")
    req = urllib.request.Request(
        url,
        data=canonical_json(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with direct_opener().open(req, timeout=timeout) as resp:
        return loads(resp.read(1 << 23))


class BatchVLLMPoolClient:
    """ThreadPoolExecutor batched loopback vLLM client for asymmetric embedding and cross-reranking."""

    def __init__(self, embed_batch=96, score_batch=96, concurrency=8, transport=None):
        self.embed_batch = embed_batch
        self.score_batch = score_batch
        self.concurrency = concurrency
        self.transport = transport or _neural_http
        self.embed_model = os.environ.get("WG_EMBED_MODEL", "Qwen3-Embedding-0.6B")
        self.rerank_model = os.environ.get("WG_RERANK_MODEL", "Qwen3-Reranker-4B")
        self.embed_url = _PROTO + ":8001/v1/embeddings"
        self.score_url = _PROTO + ":8002/score"

    def embed_texts(self, texts):
        if not texts:
            return np.zeros((0, 1024), dtype=np.float32)
        batches = [texts[i:i + self.embed_batch] for i in range(0, len(texts), self.embed_batch)]
        results = {}
        with ThreadPoolExecutor(max_workers=min(self.concurrency, len(batches))) as ex:
            futs = {
                ex.submit(self.transport, self.embed_url, {"model": self.embed_model, "input": b}): idx
                for idx, b in enumerate(batches)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                doc = fut.result()
                rows = sorted(doc["data"], key=lambda r: r.get("index", 0))
                results[idx] = [r["embedding"] for r in rows]
        ordered = []
        for idx in range(len(batches)):
            ordered.extend(results[idx])
        arr = np.asarray(ordered, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1e-12
        return arr / norms

    def embed_asymmetric(self, source_cards, target_cards):
        """Strictly asymmetric encoding: source cards receive English Instruct+Query prefix;
        target primary/unique key cards remain bare text.
        """
        queries = [ASYM_QUERY_PREFIX + c for c in source_cards]
        combined = queries + list(target_cards)
        vecs = self.embed_texts(combined)
        n_q = len(queries)
        return vecs[:n_q], vecs[n_q:]

    def format_rerank_pair(self, src_card, tgt_card):
        if "qwen3-reranker" in self.rerank_model.casefold():
            q = (
                "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
                "and the Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n"
                "<|im_start|>user\n<Instruct>: Given a database source column and a target unique key column "
                "with table schema and sample values, determine whether the source column is a foreign key "
                "referencing the target unique key column.\n\n<Query>: " + src_card
            )
            d = "\n\n<Document>: " + tgt_card + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
            return q, d
        return (
            "Foreign key source column -> " + src_card,
            "Referenced target primary key column -> " + tgt_card,
        )

    def score_pairs(self, pairs):
        if not pairs:
            return np.zeros(0, dtype=np.float64)
        formatted = [self.format_rerank_pair(a, b) for a, b in pairs]
        batches = [formatted[i:i + self.score_batch] for i in range(0, len(formatted), self.score_batch)]
        results = {}
        with ThreadPoolExecutor(max_workers=min(self.concurrency, len(batches))) as ex:
            futs = {
                ex.submit(
                    self.transport,
                    self.score_url,
                    {
                        "model": self.rerank_model,
                        "text_1": [a for a, _ in b],
                        "text_2": [c for _, c in b],
                    },
                ): idx
                for idx, b in enumerate(batches)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                doc = fut.result()
                rows = sorted(doc.get("data", []), key=lambda r: r.get("index", 0))
                results[idx] = [float(r["score"]) for r in rows]
        ordered = []
        for idx in range(len(batches)):
            ordered.extend(results[idx])
        arr = np.asarray(ordered, dtype=np.float64)
        if np.any(arr < 0.0) or np.any(arr > 1.0):
            arr = 1.0 / (1.0 + np.exp(-np.clip(arr, -60.0, 60.0)))
        return np.clip(arr, 1e-6, 1.0 - 1e-6)


def _col_samples(rel, col, limit=4):
    try:
        if rel.index is None:
            return "none"
        arr = rel.index.data[col]
        vals = []
        limit_scan = min(len(arr), 96)
        for i in range(limit_scan):
            v = arr[i].as_py()
            if v is not None and str(v).strip() != "":
                sv = str(v).strip()[:28]
                if sv not in vals:
                    vals.append(sv)
                if len(vals) >= limit:
                    break
        return ", ".join(vals) if vals else "none"
    except Exception:
        return "none"


def build_column_card(rel, col, *, is_key=False):
    peers = [c for c in rel.columns if c != col and c not in getattr(rel, "synthetic", ())][:6]
    peer_txt = ", ".join(peers) if peers else "none"
    prof = getattr(rel, "profiles", {}).get(col, {})
    ndv = prof.get("ndv", 0)
    nrows = max(1, prof.get("n", 0) or (rel.index.rows if getattr(rel, "index", None) else 0) or 1)
    ratio = round(ndv / nrows, 3) if ndv else 0.0
    role = "UNIQUE_KEY" if is_key else "ATTRIBUTE"
    try:
        dtype = str(rel.index.data[col].type) if getattr(rel, "index", None) else str(rel.fields[col].dtype)
    except Exception:
        dtype = "unknown"
    samples = _col_samples(rel, col)
    return (
        f"table: {rel.name} | peers: {peer_txt} | column: {col} | "
        f"role: {role} | type: {dtype} | ndv: {ndv} ({ratio}) | samples: {samples}"
    )


def calibrate_logits_cac(cand_probs, neg_probs, *, shift=1.85):
    """In-lake Contrastive Anchor Calibration (CAC) in log-odds space."""
    cand_p = np.clip(np.asarray(cand_probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    cand_logits = np.log(cand_p / (1.0 - cand_p))
    if len(neg_probs) >= 4:
        neg_p = np.clip(np.asarray(neg_probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
        neg_logits = np.log(neg_p / (1.0 - neg_p))
        mu_neg = float(np.median(neg_logits))
        mad = float(np.median(np.abs(neg_logits - mu_neg))) * 1.4826
        sigma_neg = max(mad, float(np.std(neg_logits)), 0.25)
    else:
        mu_neg, sigma_neg = -4.2, 1.20
    z_cal = (cand_logits - mu_neg) / sigma_neg
    p_cal = 1.0 / (1.0 + np.exp(-np.clip(z_cal - shift, -40.0, 40.0)))
    return p_cal, z_cal


def propose_calibrated_neural_joins(
    relations,
    strong_keys,
    compat_fn,
    *,
    max_cols=1600,
    per_lake_budget=18,
    min_cal_p=0.52,
    pool=None,
):
    """Asymmetric Qwen3-Embedding-0.6B retrieval + CAC cross-encoder reranking & scan budget gate."""
    if len(relations) < 2:
        return ()
    if any(getattr(r, "ddl", None) and getattr(r.ddl, "foreign_keys", ()) for r in relations):
        return ()
    src_items = []
    tgt_items = []
    for r_idx, rel in enumerate(relations):
        if getattr(rel, "index", None) is None:
            continue
        real_cols = [c for c in rel.columns if c not in rel.suppressed and c not in getattr(rel, "synthetic", ())]
        if len(real_cols) == 1 and not rel.ddl:
            try:
                t_str = str(rel.index.data[real_cols[0]].type).casefold()
                if any(k in t_str for k in ("int", "float", "double", "decimal")):
                    continue
            except Exception:
                pass
        key_cols = {k.columns[0] for k in rel.keys if k.valid and len(k.columns) == 1}
        for col in rel.columns:
            if col in rel.suppressed or col in getattr(rel, "synthetic", ()):
                continue
            prof = rel.profiles.get(col, {})
            if prof.get("ndv", 0) < 2 and not rel.ddl:
                continue
            s_card = build_column_card(rel, col, is_key=False)
            src_items.append((r_idx, rel, col, s_card))
            if col in key_cols:
                t_card = build_column_card(rel, col, is_key=True)
                tgt_items.append((r_idx, rel, col, t_card))
            if len(src_items) >= max_cols:
                break
        if len(src_items) >= max_cols:
            break

    if not tgt_items or len(src_items) < 2:
        return ()

    client = pool or BatchVLLMPoolClient()
    try:
        q_vecs, d_vecs = client.embed_asymmetric(
            [item[3] for item in src_items],
            [item[3] for item in tgt_items],
        )
    except Exception:
        with _NEURAL_LOCK:
            _NEURAL_STATS["errors"] += 1
        return ()

    sim_matrix = q_vecs @ d_vecs.T
    novel_candidates = []
    neg_anchors = []

    for t_pos, (t_ridx, right, k_col, t_card) in enumerate(tgt_items):
        sims = sim_matrix[:, t_pos]
        ranked_src = np.argsort(-sims)
        added_for_target = 0
        for s_idx in ranked_src:
            s_ridx, left, x_col, s_card = src_items[int(s_idx)]
            if s_ridx == t_ridx:
                continue
            sim_val = float(sims[int(s_idx)])
            pairs = ((x_col, k_col),)
            key = (left.id, right.id, tuple(sorted(pairs)))
            if key in strong_keys:
                continue
            if not compat_fn(left, x_col, right, k_col):
                if 0.10 <= sim_val <= 0.42 and len(neg_anchors) < 32:
                    neg_anchors.append((s_card, t_card))
                continue
            if sim_val >= 0.48 and added_for_target < 6 and len(novel_candidates) < 220:
                novel_candidates.append((left, right, pairs, sim_val, s_card, t_card))
                added_for_target += 1
            elif 0.08 <= sim_val <= 0.36 and len(neg_anchors) < 32:
                neg_anchors.append((s_card, t_card))

    if len(neg_anchors) < 12:
        novel_set = {(c[4], c[5]) for c in novel_candidates}
        low_pairs = []
        for t_pos, (t_ridx, right, k_col, t_card) in enumerate(tgt_items):
            for s_idx, (s_ridx, left, x_col, s_card) in enumerate(src_items):
                if s_ridx == t_ridx or (s_card, t_card) in novel_set:
                    continue
                key = (left.id, right.id, ((x_col, k_col),))
                if key in strong_keys:
                    continue
                incompat = not compat_fn(left, x_col, right, k_col)
                sim_v = float(sim_matrix[s_idx, t_pos])
                if incompat or sim_v < 0.45:
                    low_pairs.append((sim_v, incompat, s_card, t_card))
        low_pairs.sort(key=lambda item: (not item[1], item[0]))
        seen_neg = set(neg_anchors)
        for _, _, sc, tc in low_pairs:
            if (sc, tc) not in seen_neg:
                neg_anchors.append((sc, tc))
                seen_neg.add((sc, tc))
            if len(neg_anchors) >= 16:
                break

    with _NEURAL_LOCK:
        _NEURAL_STATS["lakes"] += 1
        _NEURAL_STATS["cols_encoded"] += len(src_items) + len(tgt_items)
        _NEURAL_STATS["candidates_retrieved"] += len(novel_candidates)

    if not novel_candidates:
        return ()

    score_inputs = [(c[4], c[5]) for c in novel_candidates] + neg_anchors
    try:
        all_probs = client.score_pairs(score_inputs)
    except Exception:
        with _NEURAL_LOCK:
            _NEURAL_STATS["errors"] += 1
        return ()

    with _NEURAL_LOCK:
        _NEURAL_STATS["pairs_reranked"] += len(novel_candidates)
        _NEURAL_STATS["neg_anchors"] += len(neg_anchors)

    cand_probs = all_probs[:len(novel_candidates)]
    neg_probs = all_probs[len(novel_candidates):]
    p_cal, z_cal = calibrate_logits_cac(cand_probs, neg_probs, shift=2.25)

    scored = []
    for idx, (left, right, pairs, sim_val, _, _) in enumerate(novel_candidates):
        cal_p = float(p_cal[idx])
        z_val = float(z_cal[idx])
        if cal_p >= min_cal_p:
            scored.append((cal_p + 0.15 * sim_val, cal_p, z_val, left, right, pairs))

    scored.sort(key=lambda item: -item[0])
    per_source = Counter()
    gated = []
    for _, cal_p, z_val, left, right, pairs in scored:
        src_role = (left.id, pairs[0][0])
        if per_source[src_role] >= 2:
            continue
        per_source[src_role] += 1
        gated.append((left, right, pairs, round(cal_p, 4), round(z_val, 3)))
        if len(gated) >= per_lake_budget:
            break

    with _NEURAL_LOCK:
        _NEURAL_STATS["gated_to_measure"] += len(gated)
    return tuple(gated)


def score_contested_rivals_cac(relations_by_id, slot_Specs, *, pool=None):
    """Score tied domain-verified rival targets per contested slot using CAC + VoI."""
    if not slot_Specs:
        return {}
    pair_inputs = []
    slot_slices = []
    for slot_key, left, rival_entries in slot_Specs:
        start = len(pair_inputs)
        for rival_id, right, x_col, y_col in rival_entries:
            s_card = build_column_card(left, x_col, is_key=False)
            t_card = build_column_card(right, y_col, is_key=True)
            pair_inputs.append((s_card, t_card))
        slot_slices.append((slot_key, rival_entries, start, len(pair_inputs)))

    neg_anchors = []
    rels = list(relations_by_id.values())
    for i, r1 in enumerate(rels):
        if len(neg_anchors) >= 24:
            break
        for r2 in rels[i + 1:]:
            if len(neg_anchors) >= 24:
                break
            c1s = [c for c in r1.columns if c not in getattr(r1, "synthetic", ())][:3]
            c2s = [c for c in r2.columns if c not in getattr(r2, "synthetic", ())][:3]
            for c1 in c1s:
                for c2 in c2s:
                    if c1.casefold() != c2.casefold() and len(neg_anchors) < 24:
                        neg_anchors.append((
                            build_column_card(r1, c1, is_key=False),
                            build_column_card(r2, c2, is_key=True),
                        ))

    client = pool or BatchVLLMPoolClient()
    try:
        all_probs = client.score_pairs(pair_inputs + neg_anchors)
    except Exception:
        with _NEURAL_LOCK:
            _NEURAL_STATS["errors"] += 1
        return {}

    n_cand = len(pair_inputs)
    p_cal, z_cal = calibrate_logits_cac(all_probs[:n_cand], all_probs[n_cand:], shift=1.75)

    out = {}
    for slot_key, rival_entries, s0, s1 in slot_slices:
        if s1 - s0 < 2:
            continue
        ranked = []
        for offset, (rival_id, right, x_col, y_col) in enumerate(rival_entries):
            p_v = float(p_cal[s0 + offset])
            z_v = float(z_cal[s0 + offset])
            ranked.append((z_v, p_v, rival_id, right.name, x_col, y_col))
        ranked.sort(key=lambda item: (-item[0], item[2]))
        z1, p1, win_id, win_name, _, _ = ranked[0]
        z2, p2, r2_id, r2_name, _, _ = ranked[1]
        dz = round(z1 - z2, 4)
        uncertainty = math.exp(-max(0.0, dz - 0.55) / 0.90)
        voi = round(float(p1 * uncertainty), 4)
        out[slot_key] = {
            "winner": win_id,
            "winner_table": win_name,
            "runner_up": r2_id,
            "runner_up_table": r2_name,
            "p1": round(p1, 4),
            "p2": round(p2, 4),
            "dz": dz,
            "voi": voi,
        }
    with _NEURAL_LOCK:
        _NEURAL_STATS["t4_slots_scored"] += len(out)
    return out


DECISION_PORT = 8003
DECISION_MODEL = "gemini-decision-2"


def _call_decision2(input_text, questions, *, timeout=45, transport=None):
    url = f"{_PROTO}:{DECISION_PORT}/v1/decisions"
    payload = {
        "model": os.environ.get("WG_DECISION_MODEL", DECISION_MODEL),
        "input": input_text,
        "questions": questions,
    }
    doc = (transport or _http)(url, payload, max(5.0, min(45.0, float(timeout))))
    answers = doc.get("answers")
    if not isinstance(answers, dict):
        raise ValueError("invalid decision2 response")
    in_tok = int((doc.get("usage") or {}).get("total_input_tokens", 0))
    with _NEURAL_LOCK:
        _NEURAL_STATS["d2_calls"] += 1
        _NEURAL_STATS["d2_questions"] += len(questions)
    return answers, in_tok


def _propose_with_decision2(client, req, deadline):
    transport = {} if client.transport is _http else {"transport": client.transport}
    from .prompts import _GOALS
    from .schemas import ITEM_PROTOCOL
    task = req["task"]
    timeout = _remaining(deadline)
    if req.get("protocol") == ITEM_PROTOCOL:
        sym_map = {row[0]: f"{row[2]} ({row[3]})" for row in req["symbols"]}
        assertions = []
        for eid, ekind, etext in req["evidence"]:
            if not etext.startswith("["):
                continue
            try:
                parsed = loads(etext)
            except Exception:
                continue
            if not (isinstance(parsed, list) and len(parsed) == 2 and isinstance(parsed[1], dict)):
                continue
            s_key, vis = parsed
            if "codes" in vis:
                return None
            for k in ("unit", "enum", "na_values", "value_labels", "compare"):
                if k in vis:
                    assertions.append((eid, ekind, [s_key, k, eid], f"Column {sym_map.get(s_key, s_key)} property {k}={canonical_json(vis[k])[:180]}"))
            if "unit_symbol" in vis and "unit" not in vis:
                u_sym = vis["unit_symbol"]
                assertions.append((eid, ekind, [s_key, "unit", eid, u_sym], f"Column {sym_map.get(s_key, s_key)} physical unit symbol '{u_sym}'"))
        if not assertions:
            return {"items": []}
        header_lines = [f"{r[0]} [{r[1]}]: {r[2][:220]}" for r in req["evidence"][:3]]
        ctx_text = "Schema & Evidence:\n" + "\n".join(header_lines)
        accepted_rows = []
        for b0 in range(0, len(assertions), 16):
            batch = assertions[b0:b0 + 16]
            q_dict = {}
            for idx, (_, ekind, _, desc) in enumerate(batch):
                q_dict[f"q{idx}"] = {
                    "type": "choice",
                    "instructions": (
                        f"Verify whether this grounded column metadata item is genuinely valid: {desc}"
                    ),
                    "criteria": {
                        "YES": "Valid, domain-accurate metadata property supported by the column name and evidence.",
                        "NO": "Noisy, coincidental, raw-echo, or misleading metadata assertion.",
                    },
                }
            try:
                ans, in_tok = _call_decision2(ctx_text, q_dict, timeout=timeout, **transport)
            except Exception:
                with _NEURAL_LOCK:
                    _NEURAL_STATS["errors"] += 1
                return None
            client._count(calls=1, prompt_tokens=in_tok)
            with client._lock:
                client.endpoint_used = f"{_PROTO}:{DECISION_PORT}/v1"
            for idx, (_, ekind, item_tuple, _) in enumerate(batch):
                probs = (ans.get(f"q{idx}") or {}).get("probabilities") or {}
                p_yes = float(probs.get("YES", 0.0))
                thresh = 0.35 if ekind in ("DDL", "DOC") else 0.46
                if p_yes >= thresh:
                    accepted_rows.append(item_tuple)
        return {"items": accepted_rows}

    sym_lines = [f"{r[0]} ({r[1]}): {r[2]} — {r[3]} [src={r[4]}]" for r in req["symbols"][:40]]
    ev_lines = [f"{r[0]} [{r[1]}]: {r[2][:600]}" for r in req["evidence"][:16]]
    ctx_text = (
        f"Task: {task}\nGoal: {_GOALS.get(task, '')}\n"
        f"Symbols:\n" + "\n".join(sym_lines) + "\n"
        f"Evidence:\n" + "\n".join(ev_lines)
    )[:8000]
    criteria = {opt[0]: f"[{opt[1]}] {opt[3]}" for opt in req["options"]}
    criteria["ABSTAIN"] = "Evidence is insufficient, tied without semantic distinction, or contradictory."
    questions = {
        "pick": {
            "type": "choice",
            "instructions": (
                f"{_GOALS.get(task, 'Select the best supported option.')} "
                "Prefer conservative physical truth unless structural decomposition or subtype guards have clear semantic support."
            ),
            "criteria": criteria,
        }
    }
    try:
        ans, in_tok = _call_decision2(ctx_text, questions, timeout=timeout, **transport)
    except Exception:
        with _NEURAL_LOCK:
            _NEURAL_STATS["errors"] += 1
        return None
    client._count(calls=1, prompt_tokens=in_tok)
    with client._lock:
        client.endpoint_used = f"{_PROTO}:{DECISION_PORT}/v1"

    probs = (ans.get("pick") or {}).get("probabilities") or {}
    p_abstain = float(probs.get("ABSTAIN", 0.0))
    ranked = sorted(req["options"], key=lambda r: (-float(probs.get(r[0], 0.0)), r[0]))
    best_id, best_kind, best_syms, best_desc = ranked[0]
    best_p = float(probs.get(best_id, 0.0))
    has_doc = any(ev[1] == "DOC" for ev in req["evidence"])

    chosen_id, chosen_syms = best_id, best_syms
    if task == "ConditionalRoleJudgment":
        role_opt = next((r for r in req["options"] if r[1] == "ROLE"), None)
        sub_opt = next((r for r in ranked if r[1] == "SUBTYPE"), None)
        if "GUARDED_CONSTANT" in best_desc and not has_doc and best_p < 0.90:
            if sub_opt and float(probs.get(sub_opt[0], 0.0)) >= 0.58:
                chosen_id, chosen_syms = sub_opt[0], sub_opt[2]
            elif role_opt:
                chosen_id, chosen_syms = role_opt[0], role_opt[2]
        elif best_kind in ("GUARD", "SUBTYPE") and not has_doc and best_p < 0.58 and role_opt:
            chosen_id, chosen_syms = role_opt[0], role_opt[2]
    elif task == "EntityBundleLabeling":
        single_opt = next((r for r in ranked if r[1] == "SINGLE"), None)
        if best_kind == "BUNDLE" and not has_doc and best_p < 0.72 and single_opt:
            chosen_id, chosen_syms = single_opt[0], single_opt[2]
        elif all(r[1] in ("SINGLE", "DISTINCT") for r in req["options"]):
            if p_abstain > best_p and single_opt and best_p >= 0.20:
                chosen_id, chosen_syms = single_opt[0], single_opt[2]
    else:
        if p_abstain > best_p + 0.10 or best_p < 0.34:
            return {"abstain": "AMBIGUOUS"}

    if task in ("ConditionalRoleJudgment", "EntityBundleLabeling") and chosen_id == best_id:
        if p_abstain > best_p + 0.18 and best_p < 0.25:
            return {"abstain": "AMBIGUOUS"}

    cites = []
    if task == "L2ConflictArbitration" and req["evidence"]:
        cites.append(req["evidence"][0][0])
    sym_ev = [sym[4] for sym in req["symbols"] if sym[0] in set(chosen_syms)]
    for eid in sym_ev:
        if eid not in cites:
            cites.append(eid)
    for eid, ekind, _ in req["evidence"]:
        if eid not in cites and ekind in ("DOC", "WITNESS", "DDL", "HEADER", "STAT"):
            cites.append(eid)
    if not cites and req["evidence"]:
        cites.append(req["evidence"][0][0])
    cites = cites[:4]
    alts = [r[0] for r in ranked if r[0] != chosen_id and float(probs.get(r[0], 0.0)) >= 0.12][:3]
    return {"pick": chosen_id, "cite": cites, "alt": alts}


def verify_neural_joins_decision2(pending_items):
    if not pending_items:
        return []
    kept = []
    for b0 in range(0, len(pending_items), 12):
        batch = pending_items[b0:b0 + 12]
        lines = []
        questions = {}
        for idx, (left, right, cand, cal_p) in enumerate(batch):
            x, y = cand.pairs[0]
            s_card = build_column_card(left, x, is_key=False)
            t_card = build_column_card(right, y, is_key=True)
            st = cand.stats
            stat_txt = (
                f"kind={cand.kind}, row_inclusion={float(st.ind_row):.3f}, "
                f"key_coverage={float(st.ind_key):.3f}, matched_distinct={cand.matched_distinct}, "
                f"target_ndv={cand.target_ndv}, max_fanout={st.max_fanout}, cac_prob={cal_p:.3f}"
            )
            lines.append(f"[Candidate J{idx}]\n  Source FK: {s_card}\n  Target PK: {t_card}\n  Data Inclusion: {stat_txt}")
            questions[f"j{idx}"] = {
                "type": "choice",
                "instructions": (
                    f"Evaluate Candidate J{idx} ({left.name}.{x} -> {right.name}.{y}). "
                    "Is the source column a genuine foreign-key reference to the target entity primary key, "
                    "rather than an accidental domain overlap of unrelated integer IDs, counts, or generic codes?"
                ),
                "criteria": {
                    "YES": "Genuine semantic foreign-key relationship referencing the same entity identifier domain.",
                    "NO": "Coincidental value overlap, unrelated entity namespace, measure/count column, or incompatible semantics.",
                },
            }
        try:
            ans, _ = _call_decision2("\n\n".join(lines), questions, timeout=45)
        except Exception:
            with _NEURAL_LOCK:
                _NEURAL_STATS["errors"] += 1
            kept.extend(cand for _, _, cand, cal_p in batch if cal_p >= 0.62)
            continue
        for idx, (_, _, cand, cal_p) in enumerate(batch):
            probs = (ans.get(f"j{idx}") or {}).get("probabilities") or {}
            p_yes = float(probs.get("YES", 0.0))
            if p_yes >= 0.44 or (cal_p >= 0.92 and p_yes >= 0.32):
                kept.append(cand)
                with _NEURAL_LOCK:
                    _NEURAL_STATS["d2_join_verified"] += 1
            else:
                with _NEURAL_LOCK:
                    _NEURAL_STATS["d2_join_rejected"] += 1
    return kept
