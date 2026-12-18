import re
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection

# Every retrieval path uses this filter, on top of RLS (docs/decisions/0004).
ACL_FILTER = """
    c.tenant_id = %(tenant_id)s
    AND c.principals && %(principals)s::text[]
    AND d.deleted_at IS NULL
"""


# Question words and fillers, English and Hinglish. The 'simple' text config keeps every word,
# so without this list "how" and "kaise" would count as much as "sponsor".
STOPWORDS = frozenset(
    """
    a about all am an and any are as at be been being but by can could did do does doing for
    from had has have how i if in into is it its me my no not of on or our should so than that
    the their them then there these they this those to up us was we were what when where which
    who whom why will with would you your
    aur bhi hai hain ho hota hote hoti ka kab kahan kaise kar karna karte karun karein ke ki kis
    kisko kitna kitne ko kya kyun liye me mein mujhe na nahi par pe raha rahe rahi sakta
    sakte sakti se tha the to toh wala wale wali ya
    """.split()
)
# Latin and Devanagari letters and digits. Anything else, including tsquery operators, splits.
WORD = re.compile(r"[0-9a-z\u0900-\u097f]+")


def keyword_terms(query: str) -> str:
    """The query's meaningful words joined with OR, as a tsquery string.

    websearch_to_tsquery joins words with AND, so a full question matched almost no chunk
    (recall@10 0.033 on the golden set). Chunks that hold more of the words still rank higher.
    """
    words = dict.fromkeys(
        w for w in WORD.findall(query.lower()) if len(w) > 1 and w not in STOPWORDS
    )
    return " | ".join(words)


@dataclass(frozen=True)
class Hit:
    chunk_id: UUID
    doc_id: UUID
    title: str
    url: str | None
    text: str
    score: float


async def keyword_search(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    principals: list[str],
    query: str,
    limit: int = 10,
) -> list[Hit]:
    terms = keyword_terms(query)
    if not principals or not terms:
        return []
    # Safe for to_tsquery: keyword_terms leaves only letters, digits and "|".
    cur = await conn.execute(
        f"""
        SELECT c.id AS chunk_id, d.id AS doc_id, d.title, d.url, c.text,
               ts_rank_cd(c.tsv, q) AS score
        FROM chunks c
        JOIN documents d ON d.id = c.doc_id,
             to_tsquery('simple', %(terms)s) q
        WHERE {ACL_FILTER}
          AND c.tsv @@ q
        ORDER BY score DESC, c.id
        LIMIT %(limit)s
        """,
        {"tenant_id": tenant_id, "principals": principals, "terms": terms, "limit": limit},
    )
    return [Hit(**row) for row in await cur.fetchall()]
