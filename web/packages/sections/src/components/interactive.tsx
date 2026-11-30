"use client";

import type { CSSProperties } from "react";
import { useEffect, useState } from "react";

import type { SectionProps } from "./static-sections";
import { Button, Heading, Img, Paragraphs, bool, list, num, str } from "./util";

export function ImageSlider({ settings: s, ctx }: SectionProps) {
  const slides = list(s.slides);
  const [index, setIndex] = useState(0);
  const autoplay = bool(s.autoplay) && !ctx.editing && slides.length > 1;
  const interval = Math.max(2, num(s.interval, 5)) * 1000;

  useEffect(() => {
    if (!autoplay) return;
    const reduce = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduce) return;
    const t = setInterval(() => setIndex((i) => (i + 1) % slides.length), interval);
    return () => clearInterval(t);
  }, [autoplay, interval, slides.length]);

  if (!slides.length) return null;
  const current = slides[Math.min(index, slides.length - 1)]!;
  return (
    <div className="cp-slider" aria-roledescription="carousel">
      <div className="cp-hero" style={{ "--hero-h": "420px" } as CSSProperties}>
        {str(current.image) ? (
          <>
            <Img src={current.image} alt="" className="" ctx={ctx} />
            <div className="cp-hero-overlay" style={{ opacity: 0.3 }} />
          </>
        ) : null}
        <div className={`cp-hero-body ${str(current.image) ? "cp-on-image" : ""}`} aria-live={autoplay ? "off" : "polite"}>
          <Heading text={current.heading} />
          <Paragraphs text={current.text} />
          <div className="cp-row">
            <Button label={current.button_label} url={current.button_url} ctx={ctx} />
          </div>
        </div>
      </div>
      {slides.length > 1 ? (
        <div className="cp-slider-dots">
          {slides.map((_, i) => (
            <button
              key={i}
              type="button"
              aria-label={`Show slide ${i + 1}`}
              aria-current={i === index ? "true" : undefined}
              onClick={() => setIndex(i)}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Product carousel: placeholder cards in the builder, hidden on the storefront until Phase 5. */
export function ProductCarousel({ settings: s, ctx }: SectionProps) {
  if (!ctx.editing) return null;
  return (
    <div className="cp-inner">
      <Heading text={s.heading} />
      <div className="cp-carousel">
        {Array.from({ length: Math.min(num(s.limit, 10), 10) }, (_, i) => (
          <div key={i} className="cp-card">
            <div className="cp-media cp-placeholder">Product</div>
            <p style={{ marginTop: "0.5rem" }}>Product name</p>
          </div>
        ))}
      </div>
      <p className="cp-muted" style={{ fontSize: "0.8rem" }}>
        Products appear here once your catalog is set up.
      </p>
    </div>
  );
}

export function Newsletter({ settings: s, ctx }: SectionProps) {
  const [email, setEmail] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");
  return (
    <div className="cp-inner">
      <Heading text={s.heading} />
      <Paragraphs text={s.text} className="cp-muted" />
      {state === "done" ? (
        <p role="status">Thanks for subscribing!</p>
      ) : (
        <form
          className="cp-form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (ctx.editing || !ctx.newsletterEndpoint) return;
            setState("sending");
            try {
              const res = await fetch(ctx.newsletterEndpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ email }),
              });
              setState(res.ok ? "done" : "error");
            } catch {
              setState("error");
            }
          }}
        >
          <input
            type="email"
            required
            aria-label="Email address"
            placeholder={str(s.placeholder) || "Your email"}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            disabled={ctx.editing}
          />
          <button type="submit" className="cp-btn" disabled={ctx.editing || state === "sending"}>
            {str(s.button_label) || "Subscribe"}
          </button>
        </form>
      )}
      {state === "error" ? <p role="alert">Something went wrong. Please try again.</p> : null}
    </div>
  );
}
