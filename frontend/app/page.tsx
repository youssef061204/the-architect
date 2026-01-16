"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";

type Msg = { role: "user" | "assistant" | "system"; text: string };

type ApiResp = {
  reply: string;
  data?: {
    offer?: any;
    leads?: any[];
    outreach?: string;
    landing?: string;
    status?: string;
    missing_env?: string[];
    error?: string;
  };
};

function clsx(...xs: Array<string | false | undefined | null>) {
  return xs.filter(Boolean).join(" ");
}

function Card({
  title,
  subtitle,
  right,
  children,
}: {
  title: string;
  subtitle?: string;
  right?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white/90 shadow-sm backdrop-blur">
      <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <div className="text-sm font-semibold text-slate-900">{title}</div>
          {subtitle ? <div className="mt-0.5 text-xs text-slate-500">{subtitle}</div> : null}
        </div>
        {right ? <div className="pt-0.5">{right}</div> : null}
      </div>
      <div className="px-4 py-4">{children}</div>
    </div>
  );
}

function Bubble({ role, text }: { role: Msg["role"]; text: string }) {
  const isUser = role === "user";
  const isSystem = role === "system";

  return (
    <div className={clsx("mb-3 flex", isUser ? "justify-end" : "justify-start")}>
      <div
        className={clsx(
          "max-w-[86%] whitespace-pre-wrap rounded-2xl px-4 py-3 text-sm leading-relaxed",
          isSystem
            ? "bg-slate-100 text-slate-700 border border-slate-200"
            : isUser
            ? "bg-indigo-600 text-white shadow-sm"
            : "bg-slate-900 text-slate-50 shadow-sm"
        )}
      >
        {text}
      </div>
    </div>
  );
}

function TypingBubble({ label }: { label: string }) {
  return (
    <div className="mb-3 flex justify-start">
      <div className="rounded-2xl bg-slate-900 px-4 py-3 text-sm text-slate-50 shadow-sm">
        <div className="flex items-center gap-2">
          <span className="opacity-90">{label}</span>
          <span className="inline-flex items-center gap-1">
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-200 [animation-delay:-0.2s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-200 [animation-delay:-0.1s]" />
            <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-200" />
          </span>
        </div>
      </div>
    </div>
  );
}

function makeUserId() {
  const arr = new Uint32Array(2);
  crypto.getRandomValues(arr);
  return "u_" + Array.from(arr).join("");
}

async function copyToClipboard(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export default function Home() {
  const backend = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

  const [mounted, setMounted] = useState(false);
  const [userId, setUserId] = useState<string | null>(null);

  useEffect(() => {
    setMounted(true);
    setUserId((prev) => prev ?? makeUserId());
  }, []);

  const [input, setInput] = useState("");
  const [msgs, setMsgs] = useState<Msg[]>([
    {
      role: "assistant",
      text:
        "Hi — I’m The Architect.\n\n" +
        "Tell me what you want to launch and where. I’ll ask a few quick questions.\n\n" +
        "When you want me to execute the pipeline (offer → prospects → scoring → outreach → landing copy), end your message with: RUN",
    },
  ]);

  const [offer, setOffer] = useState<any | null>(null);
  const [leads, setLeads] = useState<any[] | null>(null);
  const [outreach, setOutreach] = useState<string | null>(null);
  const [landing, setLanding] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState("Thinking…");

  const canSend = input.trim().length > 0 && !!userId && !busy;

  const chatRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = chatRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [msgs, busy]);

  const topLead = useMemo(() => (leads && leads.length ? leads[0] : null), [leads]);

  async function send(forceRun?: boolean) {
    if (!userId) return;

    let text = input.trim();
    if (!text) return;

    if (forceRun && !/(\s|^)RUN(\s|$)/i.test(text)) {
      text = `${text} RUN`;
    }

    setInput("");
    setMsgs((m) => [...m, { role: "user", text }]);

    const isRun = /(\s|^)RUN(\s|$)/i.test(text);
    setBusy(true);
    setBusyLabel(isRun ? "Running pipeline…" : "Thinking…");

    const contextMsgs = [...msgs, { role: "user" as const, text }].slice(-12);

    let resp: ApiResp;
    try {
      const r = await fetch(`${backend}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: userId,
          message: text,
          context: contextMsgs,
        }),
      });
      resp = await r.json();
    } catch (e: any) {
      setBusy(false);
      setMsgs((m) => [
        ...m,
        {
          role: "assistant",
          text:
            "I couldn’t reach the backend.\n\n" +
            "Checklist:\n" +
            "• Is FastAPI running on http://localhost:8000 ?\n" +
            "• Does /docs load?\n" +
            "• Any errors in the backend terminal?",
        },
      ]);
      return;
    } finally {
      setBusy(false);
    }

    setMsgs((m) => [...m, { role: "assistant", text: resp.reply }]);

    if (resp.data?.offer) setOffer(resp.data.offer);
    if (resp.data?.leads) setLeads(resp.data.leads);
    if (typeof resp.data?.outreach === "string") setOutreach(resp.data.outreach);
    if (typeof resp.data?.landing === "string") setLanding(resp.data.landing);

    if (resp.data?.status === "missing_env" && Array.isArray(resp.data?.missing_env)) {
      setMsgs((m) => [
        ...m,
        {
          role: "system",
          text:
            "Backend is missing environment variables:\n" +
            resp.data!.missing_env!.map((x) => `• ${x}`).join("\n") +
            "\n\nOpen http://localhost:8000/health to verify.",
        },
      ]);
    }

    if (resp.data?.status === "error" && resp.data?.error) {
      setMsgs((m) => [
        ...m,
        {
          role: "system",
          text: `Backend error: ${resp.data?.error}\n(Check backend terminal for details.)`,
        },
      ]);
    }
  }

  return (
    <main className="min-h-screen bg-gradient-to-b from-slate-950 via-slate-950 to-slate-900">
      <div className="mx-auto max-w-6xl px-4 py-8">
        {/* Header */}
        <div className="flex flex-col gap-2">
          <div className="text-4xl font-bold tracking-tight text-white">
            🏛️ The Architect
          </div>
          <div className="max-w-3xl text-slate-300">
            One conversation → offer → grounded prospects → scored leads → outreach drafts → landing-page copy you can paste into Framer/Webflow/Durable.
          </div>
          <div className="text-xs text-slate-400">
            backend: <span className="font-medium text-slate-200">{backend}</span>
            <span className="mx-2">•</span>
            user_id:{" "}
            <span className="font-medium text-slate-200">{!mounted || !userId ? "loading…" : userId}</span>
          </div>
        </div>

        <div className="mt-8 grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
          {/* Chat */}
          <div className="rounded-2xl border border-slate-800 bg-slate-950/40 shadow-sm backdrop-blur">
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <div className="text-sm font-semibold text-slate-100">Chat</div>
              <div className="flex gap-2">
                <button
                  className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-100 hover:bg-slate-800 disabled:opacity-50"
                  disabled={!userId || busy || input.trim().length === 0}
                  onClick={() => send(true)}
                  title="Append RUN and execute the pipeline"
                >
                  Run pipeline
                </button>
              </div>
            </div>

            <div ref={chatRef} className="h-[540px] overflow-auto px-4 py-4">
              {msgs.map((m, i) => (
                <Bubble key={i} role={m.role} text={m.text} />
              ))}
              {busy ? <TypingBubble label={busyLabel} /> : null}
            </div>

            <div className="border-t border-slate-800 p-3">
              <div className="flex gap-2">
                <input
                  className="flex-1 rounded-2xl border border-slate-700 bg-slate-950 px-4 py-3 text-sm text-slate-100 outline-none placeholder:text-slate-500 focus:ring-2 focus:ring-indigo-500/30 disabled:opacity-60"
                  placeholder='Example: "Automate booking + missed-call follow-ups for Kingston dentists. RUN"'
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") send();
                  }}
                  disabled={!userId || busy}
                />
                <button
                  className="rounded-2xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                  disabled={!canSend}
                  onClick={() => send()}
                >
                  Send
                </button>
              </div>
              <div className="mt-2 text-xs text-slate-400">
                Tip: add <span className="font-semibold text-slate-200">RUN</span> to execute the pipeline.
              </div>
            </div>
          </div>

          {/* Panels */}
          <div className="flex flex-col gap-4">
            <Card title="Offer" subtitle={offer ? "Generated offer + lead query" : "Run the pipeline to generate"}>
              {offer ? (
                <div className="space-y-2">
                  <div className="text-base font-semibold text-slate-900">{offer.offer_name}</div>
                  <div className="text-sm text-slate-700">
                    <span className="font-medium text-slate-900">Niche:</span> {offer.niche}
                    <br />
                    <span className="font-medium text-slate-900">City:</span> {offer.city}
                  </div>
                  <div className="text-sm text-slate-700">
                    <span className="font-medium text-slate-900">Value:</span> {offer.offer_value}
                  </div>
                  {Array.isArray(offer.offer_bullets) && (
                    <ul className="list-disc pl-5 text-sm text-slate-700">
                      {offer.offer_bullets.slice(0, 5).map((b: string, i: number) => (
                        <li key={i}>{b}</li>
                      ))}
                    </ul>
                  )}
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                    <span className="font-semibold text-slate-900">Lead query:</span> {offer.lead_query}
                  </div>
                </div>
              ) : (
                <div className="text-sm text-slate-600">Run the pipeline to generate the offer.</div>
              )}
            </Card>

            <Card
              title="Top prospects (scored)"
              subtitle={leads ? "Top 5 shown" : "Run pipeline to populate"}
              right={
                topLead ? (
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700">
                    Top score: {topLead.score ?? "?"}
                  </span>
                ) : null
              }
            >
              {leads ? (
                <div className="space-y-3">
                  {leads.slice(0, 5).map((l, i) => (
                    <div key={i} className="rounded-xl border border-slate-200 bg-white p-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="font-semibold text-slate-900">{l.title || "Untitled"}</div>
                        <div className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700">
                          {typeof l.score !== "undefined" ? `Score: ${l.score}` : "Score: ?"}
                        </div>
                      </div>
                      <div className="mt-1 break-all text-xs text-slate-600">{l.url}</div>
                      {Array.isArray(l.reasons) && l.reasons.length > 0 && (
                        <ul className="mt-2 list-disc pl-5 text-xs text-slate-700">
                          {l.reasons.slice(0, 2).map((r: string, idx: number) => (
                            <li key={idx}>{r}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-sm text-slate-600">Run the pipeline to populate leads + scores.</div>
              )}
            </Card>

            <Card
              title="Landing page draft"
              subtitle="Paste this into Framer/Webflow/Durable"
              right={
                landing ? (
                  <button
                    className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                    onClick={async () => {
                      const ok = await copyToClipboard(landing);
                      setMsgs((m) => [
                        ...m,
                        { role: "system", text: ok ? "Copied landing draft to clipboard." : "Copy failed (browser blocked clipboard)." },
                      ]);
                    }}
                  >
                    Copy
                  </button>
                ) : null
              }
            >
              {landing ? (
                <div className="whitespace-pre-wrap text-sm text-slate-800">{landing}</div>
              ) : (
                <div className="text-sm text-slate-600">Run the pipeline to generate landing page copy.</div>
              )}
            </Card>

            <Card
              title="Outreach drafts"
              subtitle="Use after publishing a landing URL"
              right={
                outreach ? (
                  <button
                    className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                    onClick={async () => {
                      const ok = await copyToClipboard(outreach);
                      setMsgs((m) => [
                        ...m,
                        { role: "system", text: ok ? "Copied outreach drafts to clipboard." : "Copy failed (browser blocked clipboard)." },
                      ]);
                    }}
                  >
                    Copy
                  </button>
                ) : null
              }
            >
              {outreach ? (
                <div className="whitespace-pre-wrap text-sm text-slate-800">{outreach}</div>
              ) : (
                <div className="text-sm text-slate-600">Run the pipeline to generate outreach drafts.</div>
              )}
            </Card>

            <Card title="Next actions" subtitle="Hackathon-friendly workflow">
              <div className="space-y-2 text-sm text-slate-800">
                <div>
                  1) Paste the <span className="font-semibold">Landing page draft</span> into Framer/Webflow/Durable and publish.
                </div>
                <div>
                  2) Replace <span className="font-semibold">{`{LANDING_URL}`}</span> in outreach with your live URL.
                </div>
                <div className="text-xs text-slate-500">
                  (Integrating a real website builder API is possible later — for the demo, this is the fastest “works now” version.)
                </div>
              </div>
            </Card>
          </div>
        </div>
      </div>
    </main>
  );
}
