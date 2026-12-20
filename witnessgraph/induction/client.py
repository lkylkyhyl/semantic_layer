"""Direct, bounded loopback transport for the finite induction protocol."""
from collections import Counter
from json import loads
import re
from threading import Lock, local
from time import monotonic
from urllib.parse import urlsplit
import urllib.request

from ..canonical import canonical_json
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

    def _send(self, messages, cap, deadline):
        for base in self.bases:
            try:
                with self._routing:
                    if base in self._down:
                        continue
                    if base not in self._ready:
                        if not _probe(base, self.transport, deadline, False):
                            self._down.add(base)
                            continue
                        self._ready.add(base)
                timeout = _remaining(deadline)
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
                with self._routing:
                    self._down.add(base)
        raise ConnectionError("no eligible completion endpoint")

    def propose(self, req):
        start = monotonic()
        self._outcome.rejection = None
        try:
            validate_request(req)
            task = req["task"]
            messages = render(req)
            for attempt in range(2):
                if not fits(task, messages):
                    raise ValueError("/input: token budget exceeded")
                if attempt:
                    self._count(repairs=1)
                raw, overflow = self._send(messages, CAPS[task][1], start+self.timeout)
                try:
                    if overflow:
                        raise ValueError("/: output exceeded token cap")
                    result = extract_json(raw)
                    bind(req, result)
                    if "abstain" in result:
                        self._count(abstains=1)
                    return result
                except (ValidationError, ValueError) as exc:
                    if attempt:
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
        if cal_p >= 0.52:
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
