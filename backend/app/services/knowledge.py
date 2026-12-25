import uuid

from sqlalchemy import Select, func, select, text, update

from app.core.errors import Conflict, NotFound
from app.core.security import now
from app.db.session import after_commit
from app.models import Article, ArticleVersion, TicketCategory
from app.services.common import Actor, audit, fetch, slugify


def visible(a: Actor) -> Select:
    q = select(Article)
    if a.is_requester:
        return q.where(Article.status == "published", Article.visibility == "public")
    a.need("kb.view")
    return q


def get(a: Actor, id_: uuid.UUID, count_view: bool = False) -> Article:
    art = a.db.scalar(visible(a).where(Article.id == id_))
    if art is None:
        raise NotFound("This article does not exist, or you cannot see it.")
    if count_view and art.status == "published":
        a.db.execute(update(Article).where(Article.id == id_).values(view_count=Article.view_count + 1, updated_at=Article.updated_at))
    return art


def search_filter(q: Select, term: str) -> Select:
    """Best match first. Title words count more than words in the text."""
    tsq = func.websearch_to_tsquery(text("'english'"), term)
    return q.where(Article.search.op("@@")(tsq) | Article.title.ilike(f"%{term}%")).order_by(func.ts_rank(Article.search, tsq).desc())


def suggest_filter(a: Actor, q: Select, sentence: str) -> Select:
    """Articles for a problem written as a sentence. Any word may match, so articles that match far worse
    than the best one are dropped: they only share everyday words such as "every" or "minutes"."""
    from app.ai.rag import words
    tsq = func.websearch_to_tsquery(text("'english'"), " or ".join(dict.fromkeys(words(sentence)[:20])))
    rank = func.ts_rank(Article.search, tsq)
    best = a.db.scalar(select(func.max(rank)).where(Article.id.in_(q.with_only_columns(Article.id)))) or 0
    return q.where(Article.search.op("@@")(tsq), rank >= best * 0.5).order_by(rank.desc())


def _slug(a: Actor, title: str) -> str:
    base, n = slugify(title), 1
    s = base
    while a.db.scalar(select(Article.id).where(Article.slug == s)):
        n += 1
        s = f"{base}-{n}"
    return s


def _reindex(a: Actor, art: Article) -> None:
    from app.workers.queue import enqueue
    after_commit(a.db, lambda: enqueue("index_article", str(a.org), str(art.id)))


def create(a: Actor, data: dict) -> Article:
    a.need("kb.write")
    if data.get("category_id"):
        fetch(a.db, TicketCategory, data["category_id"], "category")
    art = Article(id=uuid.uuid4(), organization_id=a.org, slug=_slug(a, data["title"]), author_membership_id=a.id, current_version=1,
                  status="draft", view_count=0, **data)
    a.db.add(art)
    a.db.flush()
    a.db.add(ArticleVersion(organization_id=a.org, article_id=art.id, version=1, title=art.title, content=art.content, editor_membership_id=a.id))
    audit(a, "article.create", "article", art.id, title=art.title)
    return art


def edit(a: Actor, art: Article, data: dict) -> Article:
    a.need("kb.write")
    if art.status == "published":
        a.need("kb.publish")  # editing a live article changes what readers see right away
    if art.status == "archived":
        raise Conflict("Restore this article before editing it.")
    new_text = any(k in data and data[k] != getattr(art, k) for k in ("title", "content"))
    for k, v in data.items():
        setattr(art, k, v)
    if new_text:
        art.current_version += 1
        a.db.add(ArticleVersion(organization_id=a.org, article_id=art.id, version=art.current_version, title=art.title,
                                content=art.content, editor_membership_id=a.id))
    a.db.flush()
    _reindex(a, art)
    audit(a, "article.edit", "article", art.id, version=art.current_version)
    return art


def set_status(a: Actor, art: Article, status: str) -> Article:
    a.need("kb.publish")
    art.status = status
    if status == "published":
        art.published_at = art.published_at or now()
    a.db.flush()
    _reindex(a, art)
    audit(a, f"article.{status}", "article", art.id)
    return art


def restore(a: Actor, art: Article, version: int) -> Article:
    v = a.db.scalar(select(ArticleVersion).where(ArticleVersion.article_id == art.id, ArticleVersion.version == version))
    if v is None:
        raise NotFound("This version does not exist.")
    return edit(a, art, {"title": v.title, "content": v.content})
