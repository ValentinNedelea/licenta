"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";

export default function Navbar() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [q, setQ] = useState("");

  function onSearch(e: FormEvent) {
    e.preventDefault();
    const v = q.trim();
    if (v.length >= 3) {
      router.push(`/search?q=${encodeURIComponent(v)}`);
      setQ("");
    }
  }

  return (
    <header className="border-b border-stone-200 bg-white">
      <nav className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2 px-4 py-3">
        <Link href="/" className="text-lg font-bold text-amber-800">
          Bookshelf
        </Link>

        <form
          onSubmit={onSearch}
          className="order-last w-full sm:order-none sm:w-64"
        >
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Caută cărți, autori, teme..."
            className="w-full rounded border border-stone-300 px-3 py-1 text-sm"
          />
        </form>

        <div className="flex flex-wrap items-center gap-4 text-sm">
          <Link href="/books" className="hover:underline">
            Cărți
          </Link>
          <Link href="/lists" className="hover:underline">
            Liste
          </Link>
          {loading ? null : user ? (
            <>
              <Link href="/library" className="hover:underline">
                Biblioteca mea
              </Link>
              <Link href="/stats" className="hover:underline">
                Statistici
              </Link>
              <Link href="/profile" className="text-stone-600 hover:underline">
                {user.username}
              </Link>
              <button
                onClick={logout}
                className="rounded border px-3 py-1 hover:bg-stone-100"
              >
                Ieșire
              </button>
            </>
          ) : (
            <>
              <Link href="/login" className="hover:underline">
                Login
              </Link>
              <Link
                href="/register"
                className="rounded bg-amber-800 px-3 py-1 text-white hover:bg-amber-900"
              >
                Cont nou
              </Link>
            </>
          )}
        </div>
      </nav>
    </header>
  );
}
