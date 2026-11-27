import json
import time

import numpy as np
from django.core.management.base import BaseCommand, CommandError

from apps.ai.management.commands import run_experiments as rx
from apps.ai.management.commands.evaluate_recommenders import metrics
from apps.ai.models import BookEmbedding, DatasetRating

DATASET = "goodbooks10k"
SIZES = (3, 5, 10, 20, None)
METHODS = ("popularity", "cf", "content", "content_pop", "hybrid_0.5", "hybrid_adaptive")
LAM_H = 10.0  # alpha adaptiv = n / (n + LAM_H)


def topk(score, K):
    idx = np.argpartition(-score, K)[:K]
    return idx[np.argsort(-score[idx])].tolist()


def norm01(x, valid):
    out = np.zeros_like(x, dtype=np.float64)
    v = x[valid]
    lo, hi = v.min(), v.max()
    out[valid] = (v - lo) / (hi - lo + 1e-9)
    return out


def fmt(arr, i):
    return f"{arr.mean(axis=0)[i]:.4f}±{arr.std(axis=0)[i]:.4f}"


class Command(BaseCommand):
    help = "Compară popularitate, colaborativ, content-based și hibrid, pe mărimi de profil."

    def add_arguments(self, parser):
        parser.add_argument("--seeds", type=int, default=3)
        parser.add_argument("--users", type=int, default=1000)
        parser.add_argument("--k", type=int, default=10)
        parser.add_argument("--test-ratio", type=float, default=0.2)
        parser.add_argument("--chunk", type=int, default=500)
        parser.add_argument("--out", default="")

    def handle(self, *args, **o):
        t0 = time.time()
        K = o["k"]

        # folosim doar configurația câștigătoare (k=10, shrink=30) din run_experiments
        rx.KS, rx.LAMS, rx.CONFIGS = (10,), (30,), [(10, 30)]

        self.stdout.write("Citesc rating-urile...")
        users, ui, bi, rt = {}, [], [], []
        qs = DatasetRating.objects.filter(dataset=DATASET).values_list("external_user_id", "book_id", "rating")
        for u, b, r in qs.iterator(chunk_size=200_000):
            ui.append(users.setdefault(u, len(users)))
            bi.append(b)
            rt.append(r)
        if not rt:
            raise CommandError("Nu există rating-uri.")
        ui = np.array(ui, dtype=np.int32)
        rt = np.array(rt, dtype=np.float32)
        book_ids, bidx = np.unique(np.array(bi, dtype=np.int64), return_inverse=True)
        n_users, n_books = len(users), len(book_ids)

        self.stdout.write("Citesc embeddings...")
        E = np.zeros((n_books, 384), dtype=np.float32)
        pos = {int(b): i for i, b in enumerate(book_ids)}
        found = 0
        for bid, emb in BookEmbedding.objects.values_list("book_id", "embedding").iterator():
            i = pos.get(int(bid))
            if i is not None:
                E[i] = np.asarray(emb, dtype=np.float32)
                found += 1
        self.stdout.write(f"  {found:,} din {n_books:,} cărți au embedding")

        R = {}
        for seed in range(1, o["seeds"] + 1):
            ts = time.time()
            rng = np.random.default_rng(seed)
            test = rng.random(len(rt)) < o["test_ratio"]
            ui_tr, b_tr, r_tr = ui[~test], bidx[~test], rt[~test]
            ui_te, b_te, r_te = ui[test], bidx[test], rt[test]

            self.stdout.write(f"[seed {seed}] antrenez colaborativul...")
            mean, nbs = rx.all_neighbors(ui_tr, b_tr, r_tr, n_users, n_books, o["chunk"])
            nb_idx, nb_sim = nbs[(10, 30)]
            pop = np.bincount(b_tr, minlength=n_books).astype(np.float64)

            order = np.argsort(ui_tr, kind="stable")
            su, sb, sr = ui_tr[order], b_tr[order], r_tr[order]
            rel_mask = r_te >= 4
            order2 = np.argsort(ui_te[rel_mask], kind="stable")
            ru, rb = ui_te[rel_mask][order2], b_te[rel_mask][order2]
            train_count = np.bincount(ui_tr, minlength=n_users)
            cand = np.unique(ru)
            cand = cand[train_count[cand] >= 20]
            sample = rng.choice(cand, size=min(o["users"], len(cand)), replace=False)

            acc = {m: {s: [] for s in SIZES} for m in METHODS}
            for u in sample:
                a, b = np.searchsorted(su, u, "left"), np.searchsorted(su, u, "right")
                j_full, c_full = sb[a:b], sr[a:b] - mean[u]
                a2, b2 = np.searchsorted(ru, u, "left"), np.searchsorted(ru, u, "right")
                rel = set(rb[a2:b2].tolist())
                perm = rng.permutation(len(j_full))

                valid = np.ones(n_books, dtype=bool)
                valid[j_full] = False
                pop_list = topk(np.where(valid, pop, -np.inf), 2 * K)
                pn = norm01(np.log1p(pop), valid)
                
                for m in SIZES:
                    sel = perm if m is None else perm[:m]
                    j_sub, c_sub = j_full[sel], c_full[sel]
                    n = len(j_sub)

                    # colaborativ
                    cf = np.bincount(nb_idx[j_sub].ravel(),
                                     weights=(nb_sim[j_sub] * c_sub[:, None]).ravel(), minlength=n_books)
                    cf = np.where(valid, np.clip(cf, 0, None), 0.0)
                    cand_i = np.flatnonzero(cf > 0)
                    if len(cand_i) > K:
                        top = cand_i[np.argpartition(-cf[cand_i], K)[:K]]
                        cf_list = top[np.argsort(-cf[top])].tolist()
                    else:
                        cf_list = cand_i[np.argsort(-cf[cand_i])].tolist()
                    have = set(cf_list)
                    cf_rec = cf_list + [x for x in pop_list if x not in have][: K - len(cf_list)]

                    # conținut: profilul = media vectorilor cărților apreciate (peste media utilizatorului)
                    w = np.clip(c_sub, 0, None)
                    if w.sum() == 0:
                        w = np.ones_like(w)
                    prof = (w[:, None] * E[j_sub]).sum(axis=0)
                    prof /= max(float(np.linalg.norm(prof)), 1e-9)
                    cs = E @ prof
                    content_rec = topk(np.where(valid, cs, -np.inf), K)

                    cfn, cn = norm01(cf, valid), norm01(cs, valid)
                    cp_rec = topk(np.where(valid, cn + 0.3 * pn, -np.inf), K)
                    h5 = topk(np.where(valid, 0.5 * cfn + 0.5 * cn, -np.inf), K)
                    alpha = n / (n + LAM_H)
                    ha = topk(np.where(valid, alpha * cfn + (1 - alpha) * cn, -np.inf), K)

                    acc["popularity"][m].append(metrics(pop_list[:K], rel, K))
                    acc["cf"][m].append(metrics(cf_rec, rel, K))
                    acc["content"][m].append(metrics(content_rec, rel, K))
                    acc["content_pop"][m].append(metrics(cp_rec, rel, K))
                    acc["hybrid_0.5"][m].append(metrics(h5, rel, K))
                    acc["hybrid_adaptive"][m].append(metrics(ha, rel, K))

            R[seed] = {mt: {s: np.array(v).mean(axis=0) for s, v in d.items()} for mt, d in acc.items()}
            self.stdout.write(f"[seed {seed}] gata în {time.time() - ts:.0f}s (total {time.time() - t0:.0f}s)")

        seeds = list(R)
        for s in SIZES:
            name = "profil complet" if s is None else f"{s} cărți în profil"
            self.stdout.write("")
            self.stdout.write(self.style.SUCCESS(f"=== {name} (K={K}, {len(seeds)} seed-uri, medie±std) ==="))
            self.stdout.write(f"{'metodă':>16s} {'Precision':>16s} {'Recall':>16s} {'NDCG':>16s} {'HitRate':>16s}")
            for mt in METHODS:
                arr = np.array([R[sd][mt][s] for sd in seeds])
                self.stdout.write(f"{mt:>16s} {fmt(arr, 0):>16s} {fmt(arr, 1):>16s} {fmt(arr, 2):>16s} {fmt(arr, 3):>16s}")

        if o["out"]:
            payload = {
                "settings": {"seeds": seeds, "users": o["users"], "K": K, "adaptive_lambda": LAM_H},
                "results": {
                    mt: {("all" if s is None else str(s)): {
                        "mean": [round(float(x), 4) for x in np.array([R[sd][mt][s] for sd in seeds]).mean(axis=0)],
                        "std": [round(float(x), 4) for x in np.array([R[sd][mt][s] for sd in seeds]).std(axis=0)],
                    } for s in SIZES}
                    for mt in METHODS
                },
                "metric_order": ["precision", "recall", "ndcg", "hit_rate"],
            }
            with open(o["out"], "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            self.stdout.write(f"Rezultate salvate în {o['out']}")
        self.stdout.write(self.style.SUCCESS(f"Gata în {time.time() - t0:.0f}s."))