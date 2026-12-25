"""Knowledge retrieval. Combines vector similarity with keyword search and returns citable passages."""
import hashlib
import math
import re
import uuid

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Article, Chunk

LOCAL_DIM = 512
_STOP = set("a an and are as at be but by can do for from has have how i if in is it my not of on or our so that the then "
            "this to up was we what when where which who will with you your".split())


def words(s: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if w not in _STOP and len(w) > 1:
            for end in ("ing", "ed", "es", "s"):
                if len(w) > len(end) + 3 and w.endswith(end):
                    w = w[: -len(end)]
                    break
            out.append(w)
    return out


def _local(texts: list[str]) -> list[list[float]]:
    """Hashed word counts. Finds shared words, not shared meaning."""
    out = []
    for t in texts:
        v = [0.0] * LOCAL_DIM
        for w in words(t):
            h = int.from_bytes(hashlib.blake2b(w.encode(), digest_size=8).digest(), "big")
            v[h % LOCAL_DIM] += 1 if h >> 63 else -1
        v = [math.copysign(math.log1p(abs(x)), x) for x in v]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v] if any(v) else [1e-6] * LOCAL_DIM)
    return out


def embed(texts: list[str]) -> list[list[float]]:
    if settings.EMBEDDING_MODEL == "local-hash":
        return _local(texts)
    import openai
    r = openai.OpenAI(api_key=settings.OPENAI_API_KEY, timeout=30).embeddings.create(model=settings.EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in r.data]


def split(title: str, content: str, size: int = 900) -> list[str]:
    """Splits at headings and paragraphs so that a passage reads on its own."""
    out, heading, cur = [], "", ""
    for block in re.split(r"\n\s*\n", content.strip()):
        if m := re.match(r"#+\s+(.+)", block):
            if cur:
                out.append(cur)
            heading, cur = m[1].strip(), ""
            block = block[m.end():].strip()
            if not block:
                continue
        if cur and len(cur) + len(block) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{block}" if cur else (f"{heading}\n{block}" if heading else block)
    if cur:
        out.append(cur)
    return out or [title]


def index(db: Session, a: Article) -> None:
    db.execute(delete(Chunk).where(Chunk.article_id == a.id))
    if a.status != "published":
        return
    parts = split(a.title, a.content)
    for i, (p, v) in enumerate(zip(parts, embed([f"{a.title}\n{p}" for p in parts]), strict=True)):
        db.add(Chunk(organization_id=a.organization_id, article_id=a.id, chunk_index=i, chunk_content=p, embedding=v,
                     embedding_model=settings.EMBEDDING_MODEL, chunk_metadata={"version": a.current_version}))
    db.flush()


def retrieve(db: Session, query: str, public_only: bool, limit: int = 5) -> list[dict]:
    """Best passages from published articles. `public_only` is decided by the caller's role, never by the AI."""
    if not query.strip():
        return []
    allowed = [Article.status == "published"]
    if public_only:
        allowed.append(Article.visibility == "public")
    distance = Chunk.embedding.cosine_distance(embed([query])[0])
    by_vector = db.execute(select(Chunk, Article, distance.label("d")).join(Article, Article.id == Chunk.article_id)
                           .where(Chunk.embedding_model == settings.EMBEDDING_MODEL, *allowed).order_by(distance).limit(20)).all()
    terms = " or ".join(dict.fromkeys(words(query)[:20])) or query
    tsq = func.websearch_to_tsquery(text("'english'"), terms)
    rank = func.ts_rank(Article.search, tsq)
    by_word = {r.id: i for i, r in enumerate(db.execute(select(Article.id).where(Article.search.op("@@")(tsq), *allowed)
                                                        .order_by(rank.desc()).limit(10)))}
    scored: dict[uuid.UUID, dict] = {}
    for i, (c, a, d) in enumerate(by_vector):
        similarity = 1 - float(d)
        # local-hash only sees shared words, so without one a likeness is two words landing on the same number.
        if a.id not in by_word and (settings.EMBEDDING_MODEL == "local-hash" or similarity < 0.15):
            continue
        score = 1 / (10 + i) + (1 / (10 + by_word[a.id]) if a.id in by_word else 0)
        if a.id not in scored or score > scored[a.id]["score"]:
            scored[a.id] = {"article_id": a.id, "title": a.title, "slug": a.slug, "visibility": a.visibility,
                            "passage": c.chunk_content, "chunk_index": c.chunk_index, "similarity": round(similarity, 3),
                            "score": score}
    return sorted(scored.values(), key=lambda r: -r["score"])[:limit]
