"use client";

import * as storeApi from "@platform/api-client/store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { apiErrorText } from "@/features/cart/hooks";

const stars = (n: number) => "★".repeat(n) + "☆".repeat(5 - n);

/** Reviews from customers who received the product (text is rendered as plain text). */
export function Reviews({ slug }: { slug: string }) {
  const key = ["/api/v1/store/catalog/products", slug, "reviews"];
  const qc = useQueryClient();
  const page = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await storeApi.catalogProductsReviewsRetrieve(slug, { signal })).data });
  const [rating, setRating] = useState(5);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const submit = useMutation({
    mutationFn: async () => (await storeApi.catalogProductsReviewsCreate(slug, { rating, title, body })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const d = page.data;
  return (
    <section className="mt-12 grid gap-4" aria-labelledby="reviews-heading">
      <h2 id="reviews-heading" className="text-xl font-semibold">
        Reviews{d?.count ? <span className="ml-2 text-base font-normal text-muted-foreground">{d.average} / 5 · {d.count} review{d.count === 1 ? "" : "s"}</span> : null}
      </h2>
      {d && d.count === 0 ? <p className="text-sm text-muted-foreground">No reviews yet.</p> : null}
      <ul className="grid gap-4" aria-label="Customer reviews">
        {(d?.reviews ?? []).map((r) => (
          <li key={r.id} className="grid gap-1 border-b border-border pb-4 text-sm">
            <span aria-label={`${r.rating} out of 5 stars`} className="text-amber-500">{stars(r.rating)}</span>
            {r.title ? <strong>{r.title}</strong> : null}
            {r.body ? <p className="whitespace-pre-line">{r.body}</p> : null}
            <span className="text-xs text-muted-foreground">{r.author_name} · {new Date(r.created_at).toLocaleDateString("en-IN")}</span>
          </li>
        ))}
      </ul>
      {d?.can_review && !submit.isSuccess ? (
        <form className="grid max-w-xl gap-3 rounded-lg border border-border p-4 text-sm" onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}>
          <h3 className="font-semibold">Write a review</h3>
          <fieldset className="flex gap-1">
            <legend className="sr-only">Rating</legend>
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" aria-pressed={rating >= n} aria-label={`${n} star${n === 1 ? "" : "s"}`}
                onClick={() => setRating(n)} className="text-2xl text-amber-500">{rating >= n ? "★" : "☆"}</button>
            ))}
          </fieldset>
          <label className="grid gap-1"><span>Title</span><input maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} className="rounded-md border border-border px-3 py-2" /></label>
          <label className="grid gap-1"><span>Your review</span><textarea maxLength={3000} value={body} onChange={(e) => setBody(e.target.value)} className="rounded-md border border-border px-3 py-2" /></label>
          {submit.error ? <p role="alert" className="text-red-700">{apiErrorText(submit.error)}</p> : null}
          <button type="submit" disabled={submit.isPending} className="justify-self-start rounded-md bg-primary px-4 py-2 font-medium text-primary-foreground">Submit review</button>
        </form>
      ) : null}
      {submit.isSuccess ? <p role="status" className="text-sm text-green-700">Thanks for your review!</p> : null}
    </section>
  );
}
