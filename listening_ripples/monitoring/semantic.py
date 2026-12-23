"""Bounded, per-monitor grouping. Raw mentions and alerts are always preserved."""
import asyncio
import hashlib
import math
import struct
from uuid import uuid4

import httpx
from sqlalchemy import select

from listening_ripples.models.monitoring import Mention, MentionVector

RELATED = 0.86
DUPLICATE = 0.97


async def embed(client, cfg, texts):
    if not cfg.WAVES_DASHSCOPE_API_KEY:
        raise ValueError("embedding_unavailable")
    response = await client.post(
        str(cfg.WAVES_DASHSCOPE_EMBEDDING_URL), timeout=httpx.Timeout(10, connect=4),
        headers={"Authorization": "Bearer " + cfg.WAVES_DASHSCOPE_API_KEY.get_secret_value()},
        json={"model": cfg.WAVES_EMBEDDING_MODEL, "dimensions": cfg.WAVES_EMBEDDING_DIM,
              "input": [t[:2000] for t in texts], "encoding_format": "float"},
    )
    response.raise_for_status()
    data = response.json()["data"]
    if not isinstance(data, list) or len(data) != len(texts):
        raise ValueError("incomplete_embeddings")
    ordered = [None] * len(texts)
    for item in data:
        i, values = item["index"], item["embedding"]
        if type(i) is not int or not 0 <= i < len(texts) or ordered[i] is not None:
            raise ValueError("invalid_index")
        if not isinstance(values, list) or len(values) != cfg.WAVES_EMBEDDING_DIM:
            raise ValueError("invalid_dimension")
        norm = math.hypot(*values)
        if not norm or not math.isfinite(norm):
            raise ValueError("invalid_vector")
        ordered[i] = tuple(x / norm for x in values)
    return ordered


def assign(vectors, candidates, model):
    result = []
    for vector in vectors:
        # Compare unit vectors using cosine similarity. Include earlier items in this batch.
        score, event = max(((sum(a*b for a, b in zip(vector, previous)), event_id)
                            for previous, event_id in candidates), default=(-1, None))
        if score < RELATED:
            event = uuid4().hex
        candidates.append((vector, event))
        result.append(MentionVector(event_id=event, model=model, duplicate=score >= DUPLICATE,
                                    vector=struct.pack(f"<{len(vector)}f", *vector)))
    return result


async def group(db, client, cfg, mid, texts, stamp):
    if not texts:
        return []
    vectors = []
    try:
        async with asyncio.timeout(30):
            for i in range(0, len(texts), 10):
                vectors.extend(await embed(client, cfg, texts[i:i+10]))
    except (httpx.HTTPError, TimeoutError, KeyError, TypeError, ValueError, OverflowError):
        # Do not fail collection or silently associate posts using incomplete responses.
        return []
    # Keep the original DashScope namespace for previously stored vectors.
    # Two providers may expose the same model ID and dimensions but different vector spaces.
    endpoint = str(cfg.WAVES_DASHSCOPE_EMBEDDING_URL)
    model = f"{cfg.WAVES_EMBEDDING_MODEL}:{cfg.WAVES_EMBEDDING_DIM}"
    if len(model) > 128 or endpoint != "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings":
        model = "endpoint:" + hashlib.sha256(f"{endpoint}\n{model}".encode()).hexdigest()
    rows = (await db.execute(select(MentionVector.vector, MentionVector.event_id)
        .join(Mention).where(Mention.monitor_id == mid, Mention.relevant(), MentionVector.model == model,
                             Mention.collected_at >= stamp - 7 * 86400)
        .order_by(Mention.id.desc()).limit(200))).all()
    await db.commit()
    size = cfg.WAVES_EMBEDDING_DIM
    candidates = [(struct.unpack(f"<{size}f", raw), event) for raw, event in rows if len(raw) == size * 4]
    return await asyncio.to_thread(assign, vectors, candidates, model)
