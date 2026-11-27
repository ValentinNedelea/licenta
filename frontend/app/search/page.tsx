"use client";

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { Book } from "@/lib/types";
import BookCard from "@/components/BookCard";

type Resp = { query: string; results: Book[] };

const EXAMPLES = [
  "a young boy discovers he is a wizard and goes to a magical school",
  "heir to a noble family on the desert planet Arrakis",
  "cozy mystery in a small village",
  "dystopian society where books are burned",
];

function SearchInner() {
  const router = useRouter();
  const params = useSearchParams();
  const q = params.get("q") ?? "";

  const [text, setText] = useState(q);
  const [hits, setHits] = useState<Book[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setText(q);
    if (q.trim().length < 3) {
      setHits(null);
      setError("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    api<Resp>(`/api/search/semantic/?q=${encodeURIComponent(q)}&limit=24`)
      .then((d) => {
        if (!cancelled) setHits(d.results);
      })
      .catch(() => {
        if (!cancelled)
          setError("Căutarea a eșuat. Verifică dacă backend-ul rulează.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [q]);

  function go(value: string) {
    const v = value.trim();
    if (v.length >= 3) router.push(`/search?q=${encodeURIComponent(v)}`);
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    go(text);
  }

  return (
    <div>
      <h1 className="mb-1 text-2xl font-bold">Căutare</h1>
      <p className="mb-4 text-sm text-stone-600">
        Caută după titlu, autor sau descrie povestea cu cuvintele tale (cel mai
        bine în engleză).
      </p>

      <form onSubmit={onSubmit} className="mb-3 flex gap-2">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="ex: a detective in Victorian London"
          className="min-w-0 flex-1 rounded border border-stone-300 px-3 py-2"
        />
        <button className="rounded bg-amber-800 px-4 py-2 text-white hover:bg-amber-900">
          Caută
        </button>
      </form>

      {!q && (
        <div className="mt-4">
          <p className="mb-2 text-sm text-stone-500">Încearcă, de exemplu:</p>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                onClick={() => go(ex)}
                className="rounded-full border border-stone-300 bg-white px-3 py-1 text-left text-sm hover:bg-stone-100"
              >
                {ex}
              </button>
            ))}
          </div>
        </div>
      )}

      {loading && (
        <p className="mt-6 text-stone-500">
          Se caută... (prima căutare după pornirea serverului durează câteva
          secunde)
        </p>
      )}
      {error && <p className="mt-6 text-red-700">{error}</p>}

      {!loading && hits && (
        <>
          <p className="mb-3 mt-4 text-sm text-stone-500">
            {hits.length} rezultate pentru „{q}”
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            {hits.map((b) => (
              <BookCard key={b.id} book={b} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export default function SearchPage() {
  return (
    <Suspense fallback={<p className="text-stone-500">Se încarcă...</p>}>
      <SearchInner />
    </Suspense>
  );
}
