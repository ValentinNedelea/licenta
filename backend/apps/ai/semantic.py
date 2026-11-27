import math

import numpy as np
from django.conf import settings
from django.db.models import Q
from fastembed import TextEmbedding
from pgvector.django import CosineDistance
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai.models import BookEmbedding
from apps.catalog.models import Book

MODEL = "BAAI/bge-small-en-v1.5"
_model = None

W_POP = 0.06  # avantaj maxim pentru cărți populare
B_TITLE = 0.25  # textul căutat apare în titlu
B_AUTHOR = 0.15  # textul căutat apare în numele unui autor


def get_model():
    global _model
    if _model is None:
        _model = TextEmbedding(MODEL, cache_dir=str(settings.BASE_DIR / ".fastembed_cache"))
    return _model


def embed_query(text):
    vec = np.array(next(iter(get_model().embed([text]))), dtype=np.float32)
    vec /= max(float(np.linalg.norm(vec)), 1e-9)
    return vec.tolist()


def popularity(b):
    n = max(b.external_rating_count or 0, b.rating_count or 0)
    return min(math.log1p(n) / 14.0, 1.0)  # 0..1 (log, ~1M rating-uri = 1)


class SemanticSearchView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        q = (request.query_params.get("q") or "").strip()[:300]
        if len(q) < 3:
            return Response({"detail": "q trebuie să aibă cel puțin 3 caractere."}, status=400)
        try:
            limit = min(max(int(request.query_params.get("limit", 12)), 1), 50)
        except ValueError:
            limit = 12

        qvec = embed_query(q)

        # candidați: cei mai apropiați 100 după vector + potriviri pe titlu/autor
        top = list(
            BookEmbedding.objects.annotate(dist=CosineDistance("embedding", qvec))
            .order_by("dist")
            .values_list("book_id", flat=True)[:100]
        )
        kw = list(
            Book.objects.filter(Q(title__icontains=q) | Q(authors__name__icontains=q))
            .values_list("id", flat=True)
            .distinct()[:30]
        )
        ids = set(top) | set(kw)

        rows = (
            BookEmbedding.objects.filter(book_id__in=ids)
            .select_related("book")
            .prefetch_related("book__authors")
            .annotate(dist=CosineDistance("embedding", qvec))
        )

        ql = q.lower()
        scored = []
        for e in rows:
            b = e.book
            authors = [{"id": a.id, "name": a.name} for a in b.authors.all()]
            sim = 1 - float(e.dist)
            bonus = 0.0
            if ql in (b.title or "").lower():
                bonus += B_TITLE
            if any(ql in a["name"].lower() for a in authors):
                bonus += B_AUTHOR
            final = sim + W_POP * popularity(b) + bonus
            scored.append((final, sim, b, authors))
        scored.sort(key=lambda t: -t[0])

        results = []
        for final, sim, b, authors in scored[:limit]:
            results.append({
                "id": b.id,
                "title": b.title,
                "cover_img_url": b.cover_img_url,
                "avg_rating": float(b.avg_rating if b.rating_count else (b.external_avg_rating or 0)),
                "authors": authors,
                "score": round(final, 4),
                "similarity": round(sim, 4),
            })
        return Response({"query": q, "results": results})