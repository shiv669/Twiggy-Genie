"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import type { Cart, Conversation, GenieEvent, Order, Profile, Review, TurnOutcome } from "@/lib/contracts";

type Recognition = { lang: string; continuous: boolean; interimResults: boolean; onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onerror: ((event: { error: string }) => void) | null; onend: (() => void) | null; start: () => void; stop: () => void };
type RecognitionCtor = new () => Recognition;
type Memory = { enabled: boolean; cold_start: boolean; source_order_count: number; source_window: string | null; frequent_dishes: { dish_id: string; name: string; orders: number; quantity: number }[]; preferred_restaurants: { id: string; name: string; orders: number }[]; preferred_cuisines: { name: string; orders: number }[]; typical_spend_rupees: number | null; typical_spice_level: string | null; scope: string; reset_at: string | null };
const subscribeSpeech = () => () => undefined;
const readSpeechCapabilities = () => { const target = window as Window & { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }; return `${Boolean(target.SpeechRecognition || target.webkitSpeechRecognition)}:${Boolean(window.speechSynthesis && "SpeechSynthesisUtterance" in window)}`; };

async function api<T>(route: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(route, { ...options, cache: "no-store", headers: {
    ...(options.body ? { "content-type": "application/json" } : {}), ...(options.headers ?? {}),
  } });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.code ?? "SERVICE_UNAVAILABLE"), { status: response.status, code: body.code });
  return body as T;
}

const money = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
const friendlyErrors: Record<string, string> = {
  PROVIDER_PERMANENT: "Genie can’t reach its food-finding service right now. Your cart is unchanged. Please try again in a little while.",
  PROVIDER_TIMEOUT: "That took too long. Your cart is unchanged. You can safely try your message again.",
  TOOL_TRANSPORT_FAILURE: "The menu service is briefly unavailable. Your cart has not been assumed to change.",
  REVIEW_EXPIRED: "That review has expired. Please review the current cart again before ordering.",
  CART_CHANGED: "Your cart changed after this review. Please look over the updated items before continuing.",
};

export function GenieApp({ profile, onLogout, onProfileUpdate }: { profile: Profile; onLogout: () => void; onProfileUpdate: (profile: Profile) => void }) {
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; content: string; picks?: TurnOutcome["recommendations"] }[]>([]);
  const [events, setEvents] = useState<GenieEvent[]>([]);
  const [traceOpen, setTraceOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(true);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [order, setOrder] = useState<Order | null>(null);
  const [cartOpen, setCartOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [groupOpen, setGroupOpen] = useState(false);
  const [memory, setMemory] = useState<Memory | null>(null);
  const [memorySaving, setMemorySaving] = useState(false);
  const [voiceState, setVoiceState] = useState<"ready" | "listening">("ready");
  const [voiceLanguage, setVoiceLanguage] = useState("en-IN");
  const [voiceNotice, setVoiceNotice] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [orderLive, setOrderLive] = useState(false);
  const capabilities = useSyncExternalStore(subscribeSpeech, readSpeechCapabilities, () => "false:false");
  const recognitionRef = useRef<Recognition | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const streamCursor = useRef(0);

  useEffect(() => { void api<Memory>("/api/genie/preferences").then(setMemory).catch(() => undefined); }, []);

  useEffect(() => {
    const orderId = order?.order_id;
    if (!orderId) return;
    const controller = new AbortController(); let stopped = false; let cursor = "";
    void (async () => {
      for (let attempt = 0; attempt < 3 && !stopped; attempt++) {
        try {
          const response = await fetch(`/api/genie/orders/${orderId}/events`, { headers: cursor ? { "last-event-id": cursor } : {}, cache: "no-store", signal: controller.signal });
          if (!response.ok || !response.body) break;
          setOrderLive(true);
          const reader = response.body.getReader(); const decoder = new TextDecoder(); let pending = "";
          while (!stopped) {
            const chunk = await reader.read(); if (chunk.done) break; pending += decoder.decode(chunk.value, { stream: true });
            let boundary: number;
            while ((boundary = pending.indexOf("\n\n")) >= 0) {
              const frame = pending.slice(0, boundary); pending = pending.slice(boundary + 2);
              const id = frame.match(/^id: (.+)$/m)?.[1]; const kind = frame.match(/^event: (.+)$/m)?.[1]; const data = frame.match(/^data: (.+)$/m)?.[1];
              if (id) cursor = id;
              if (kind !== "order_status" || !data) continue;
              const update = JSON.parse(data) as { order_id: string; status: string; created_at: string; cancelled: boolean };
              if (update.order_id !== orderId) continue;
              setOrderLive(true);
              setOrder(current => !current || current.order_id !== orderId || current.status === update.status ? current : { ...current, status: update.status, history: [...(current.history ?? []), { status: update.status, at: update.created_at }] });
              if (update.cancelled || update.status === "DELIVERED") { stopped = true; setOrderLive(false); }
            }
          }
        } catch { setOrderLive(false); if (controller.signal.aborted) return; }
        if (!stopped && attempt < 2) await new Promise(resolve => setTimeout(resolve, 800));
      }
    })();
    return () => { stopped = true; setOrderLive(false); controller.abort(); };
  }, [order?.order_id]);

  function beginVoice() {
    const target = window as Window & { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
    const Constructor = target.SpeechRecognition || target.webkitSpeechRecognition;
    if (!Constructor) { setVoiceNotice("Speech recognition is unavailable in this browser. You can type your request."); return; }
    try {
      const recognizer = new Constructor(); recognizer.lang = voiceLanguage; recognizer.continuous = false; recognizer.interimResults = true;
      recognizer.onresult = event => { const transcript = Array.from(event.results).map(result => result[0]?.transcript || "").join("").trim(); if (transcript) setText(transcript); };
      recognizer.onerror = event => { setVoiceState("ready"); setVoiceNotice(event.error === "not-allowed" ? "Microphone access was denied. You can type instead." : "Speech recognition stopped. Review the transcript or try again."); };
      recognizer.onend = () => { setVoiceState("ready"); recognitionRef.current = null; };
      recognitionRef.current = recognizer; setVoiceNotice("Listening. Review the transcript before sending."); setVoiceState("listening"); recognizer.start();
    } catch { setVoiceState("ready"); setVoiceNotice("Could not start the microphone. You can type instead."); }
  }
  function speak(content: string) { if (!window.speechSynthesis) return; window.speechSynthesis.cancel(); const utterance = new SpeechSynthesisUtterance(content); utterance.lang = /[\u0900-\u097f]/.test(content) ? "hi-IN" : "en-IN"; utterance.onend = () => setSpeaking(false); utterance.onerror = () => setSpeaking(false); setSpeaking(true); window.speechSynthesis.speak(utterance); }

  const refresh = useCallback(async (id: string) => {
    const [record, state, reviewState] = await Promise.all([
      api<Conversation>(`/api/genie/conversations/${id}`),
      api<{ cart: Cart }>(`/api/genie/conversations/${id}/state`),
      api<{ pending_review: Review | null }>(`/api/genie/conversations/${id}/review`),
    ]);
    setConversation(record); setCart(state.cart); setReview(reviewState.pending_review);
    setMessages((record.messages ?? []).map((message) => ({ role: message.role, content: message.content })));
    if (record.last_order?.order_id) {
      const latest = await api<Order>(`/api/genie/orders/${record.last_order.order_id}`).catch(() => null);
      if (latest) setOrder(latest);
    }
  }, []);

  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" }); }, [messages, sending]);

  const consumeEvents = useCallback(async (url: string) => {
    for (let reconnect = 0; reconnect < 4; reconnect++) {
      const response = await fetch(url, { headers: streamCursor.current ? { "last-event-id": String(streamCursor.current) } : {}, cache: "no-store" });
      if (!response.ok || !response.body) throw new Error("STREAM_UNAVAILABLE");
      const reader = response.body.getReader(); const decoder = new TextDecoder(); let pending = "";
      while (true) {
        const part = await reader.read();
        if (part.done) break;
        pending += decoder.decode(part.value, { stream: true });
        let boundary;
        while ((boundary = pending.indexOf("\n\n")) >= 0) {
          const frame = pending.slice(0, boundary); pending = pending.slice(boundary + 2);
          const lines = frame.split(/\r?\n/); const id = Number(lines.find((line) => line.startsWith("id: "))?.slice(4) ?? 0);
          const kind = lines.find((line) => line.startsWith("event: "))?.slice(7);
          const payloadLine = lines.find((line) => line.startsWith("data: "))?.slice(6);
          if (!kind || !payloadLine || id <= streamCursor.current) continue;
          streamCursor.current = id;
          const payload = JSON.parse(payloadLine) as GenieEvent;
          setEvents((old) => old.some((event) => event.sequence === payload.sequence) ? old : [...old, { ...payload, code: kind }]);
          if (kind === "response_ready" && payload.text) setMessages((old) => [...old, { role: "assistant", content: payload.text ?? "" }]);
        }
      }
      if (!pending) return;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw new Error("STREAM_INTERRUPTED");
  }, []);

  const completeTurn = useCallback(async (conversationId: string, turnId: string, eventsUrl: string) => {
    try { await consumeEvents(eventsUrl); } catch { /* Read the durable turn record below. */ }
    let result: { status: string; outcome: TurnOutcome } | null = null;
    for (let attempt = 0; attempt < 45; attempt++) {
      result = await api<{ status: string; outcome: TurnOutcome }>(`/api/genie/conversations/${conversationId}/turns/${turnId}`).catch(() => null);
      if (result && result.status !== "running") break;
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    if (!result || result.status === "running") throw new Error("TURN_OUTCOME_PENDING");
    if (result.status === "failed") setError(friendlyErrors[result.outcome.code] ?? "Genie couldn’t finish that request. Your existing cart is still available.");
    await refresh(conversationId);
    if (result.outcome.recommendations?.length) setMessages((old) => {
      const lastAssistant = old.findLastIndex((message) => message.role === "assistant");
      return old.map((message, index) => index === lastAssistant ? { ...message, picks: result?.outcome.recommendations } : message);
    });
    if (result.outcome.code === "CLARIFICATION_REQUIRED" && result.outcome.question) setNotice(result.outcome.question);
  }, [consumeEvents, refresh]);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const list = await api<{ items: Conversation[] }>("/api/genie/conversations");
        let chosen = list.items[0];
        if (!chosen) chosen = await api<Conversation>("/api/genie/conversations", { method: "POST", body: "{}" });
        if (live) {
          await refresh(chosen.id);
          if (chosen.active_turn_id) {
            setSending(true); setEvents([]); streamCursor.current = 0;
            try { await completeTurn(chosen.id, chosen.active_turn_id, `/api/genie/conversations/${chosen.id}/turns/${chosen.active_turn_id}/events`); }
            catch { setError("Genie is still finishing the last request. Refresh this conversation to check its latest state."); }
            finally { setSending(false); }
          }
        }
      } catch { if (live) setError("We couldn’t open your conversation. Please refresh to reconnect."); }
      finally { if (live) setBusy(false); }
    })();
    return () => { live = false; };
  }, [completeTurn, refresh]);

  async function sendMessage(event?: FormEvent<HTMLFormElement>, direct?: string) {
    event?.preventDefault(); const content = (direct ?? text).trim();
    if (!content || !conversation || sending) return;
    setSending(true); setError(""); setNotice(""); setText(""); setEvents([]); streamCursor.current = 0;
    setMessages((old) => [...old, { role: "user", content }]);
    try {
      const turn = await api<{ turn_id: string; events_url: string }>(`/api/genie/conversations/${conversation.id}/messages`, {
        method: "POST", body: JSON.stringify({ text: content, request_id: crypto.randomUUID(), expected_revision: conversation.revision }),
      });
      await completeTurn(conversation.id, turn.turn_id, turn.events_url);
    } catch (problem) {
      const failure = problem as { code?: string };
      setError(friendlyErrors[failure.code ?? ""] ?? "We couldn’t send that. Your cart has not been assumed to change.");
      if (conversation) await refresh(conversation.id).catch(() => undefined);
    } finally { setSending(false); }
  }

  async function confirm(high = false) {
    if (!conversation || !review || sending) return;
    setSending(true); setError(""); setNotice("");
    const route = `/api/genie/conversations/${conversation.id}/reviews/${review.review_id}/${high ? "confirm-high-value" : "confirm"}`;
    try {
      const result = await api<{ code: string; text: string; review?: Review; order?: Order }>(route, {
        method: "POST", body: JSON.stringify({ cart_revision: review.preview.cart_revision, total_rupees: review.preview.grand_total_rupees }),
      });
      if (result.code === "HIGH_VALUE_CONSENT_REQUIRED" && result.review) {
        setReview(result.review); setNotice("The total is over ₹2,000. Please review the amount and confirm once more.");
      } else if (result.code === "ORDER_PLACED" && result.order) {
        setOrder(result.order); setReview(null); setNotice("Your simulated order is placed.");
      } else setNotice(result.text);
      await refresh(conversation.id);
    } catch (problem) {
      const failure = problem as { code?: string };
      setError(friendlyErrors[failure.code ?? ""] ?? "We couldn’t confirm this review. Check the cart and review it again.");
      await refresh(conversation.id).catch(() => undefined);
    } finally { setSending(false); }
  }

  async function setQuantity(dish: string, quantity: number) {
    if (!conversation || !cart) return;
    setError("");
    try {
      await api(`/api/genie/conversations/${conversation.id}/cart/items/${encodeURIComponent(dish)}`, {
        method: "PATCH", body: JSON.stringify({ quantity, expected_revision: cart.revision }),
      });
      await refresh(conversation.id);
    } catch (problem) { const failure = problem as { code?: string }; setError(friendlyErrors[failure.code ?? ""] ?? "That change wasn’t applied. The cart below shows its current contents."); await refresh(conversation.id); }
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST", body: "{}" }).catch(() => undefined);
    onLogout();
  }

  if (busy) return <main className="app-loading"><span className="brand-mark">g</span><p>Opening your table…</p></main>;
  return <main className={`genie-shell ${cartOpen ? "cart-sheet-open" : ""}`}>
    <header className="app-header">
      <div className="app-brand"><span className="brand-mark">g</span><div><strong>Twiggy Genie</strong><small>Good food, your way</small></div></div>
      <div className="header-actions"><button className="quiet-button" onClick={() => setHistoryOpen((open) => !open)} aria-expanded={historyOpen}>Conversations</button><button className="quiet-button group-open-button" onClick={() => setGroupOpen(true)}>Group order</button><button className="profile-chip" onClick={() => setProfileOpen((open) => !open)} aria-expanded={profileOpen}><span>{profile.name.slice(0,1).toUpperCase()}</span>{profile.name}<b>Profile</b></button></div>
    </header>
    {historyOpen && <ConversationHistory current={conversation?.id} onOpen={async (id) => { setBusy(true); setHistoryOpen(false); await refresh(id); setBusy(false); }} />}
    {profileOpen && <ProfileEditor profile={profile} onClose={() => setProfileOpen(false)} onSave={async () => { const next = await api<Profile>("/api/profile"); onProfileUpdate(next); setProfileOpen(false); }} onLogout={logout} />}
    {groupOpen && <GroupCartPanel profile={profile} onClose={() => setGroupOpen(false)} />}
    <div className="workarea">
      <section className="chat-column" aria-label="Conversation with Genie">
        <div className="chat-heading"><p className="eyebrow">YOUR TABLE, YOUR CALL</p><h1>What sounds good?</h1><p>Tell me what you’re in the mood for, and I’ll find a meal that fits.</p></div>
        <div className="profile-safety"><span>{profile.diet === "veg" ? "Vegetarian" : profile.diet === "nonveg" ? "No diet filter" : profile.diet === "jain" ? "Jain" : "Eggetarian"}</span>{profile.allergens.length > 0 && <> · avoids {profile.allergens.map((item) => item.replaceAll("_", " ")).join(", ")}</>}</div>
        <div className="conversation" ref={scrollRef} aria-live="polite">
          {messages.length === 0 && <div className="starter"><span className="genie-avatar">g</span><div className="starter-copy"><strong>Hi {profile.name.split(" ")[0]}, I’m Genie.</strong><p>What are you craving today?</p></div><div className="suggestions">{["Something spicy and veg", "A filling lunch under ₹300", "Show me a Jain-friendly meal"].map((suggestion) => <button key={suggestion} onClick={() => { void sendMessage(undefined, suggestion); }}>{suggestion}<span>↗</span></button>)}</div></div>}
          {messages.map((message, index) => <div className={`message-row ${message.role}`} key={`${index}-${message.role}`}>
            {message.role === "assistant" && <span className="genie-avatar small">g</span>}
            <div className="message-content"><div className="bubble">{message.content}</div>{capabilities.endsWith(":true") && message.role === "assistant" && <button className="speak-button" type="button" onClick={() => speaking ? window.speechSynthesis.cancel() : speak(message.content)}>{speaking ? "Stop speaking" : "Listen"}</button>}{message.picks?.length ? <div className="pick-list">{message.picks.map((pick) => <div className="pick" key={pick.dish_id}><div><strong>{pick.dish_name}</strong><small>{pick.eta_minutes} min delivery</small></div><b>{money(pick.price_rupees)}</b></div>)}</div> : null}</div>
          </div>)}
          {sending && <div className="activity"><span className="activity-dot" />{events.at(-1)?.tool ? `${humanTool(events.at(-1)?.tool)}…` : "Finding a good fit…"}</div>}
        </div>
        {notice && <div className="notice" role="status">{notice}</div>}
        {error && <div className="error-banner" role="alert"><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss">×</button></div>}
        <div className="trace-wrap"><button className="trace-toggle" onClick={() => setTraceOpen((open) => !open)} aria-expanded={traceOpen}>{traceOpen ? "Hide" : "View"} Genie’s activity {events.length > 0 && <span>{events.filter((event) => event.code?.startsWith("tool_")).length} menu checks</span>}⌄</button>
          {traceOpen && <div className="trace-list">{events.filter((event) => event.code?.startsWith("tool_") || event.code === "selective_route").map((event) => <div key={event.sequence}><span className="trace-dot" /><strong>{event.code === "selective_route" ? "Planning" : humanTool(event.tool)}</strong><small>{event.outcome ?? (event.duration_seconds ? `${event.duration_seconds.toFixed(1)} sec` : "Working")}</small></div>)}</div>}
        </div>
        {voiceNotice && <div className="voice-notice" role="status">{voiceNotice}<button type="button" onClick={() => setVoiceNotice("")} aria-label="Dismiss voice message">x</button></div>}
        <div className="voice-controls"><label><span>Speech language</span><select aria-label="Speech language" value={voiceLanguage} onChange={event => setVoiceLanguage(event.target.value)} disabled={voiceState === "listening"}><option value="en-IN">English</option><option value="hi-IN">&#x939;&#x93f;&#x928;&#x94d;&#x926;&#x940;</option></select></label><button className={voiceState === "listening" ? "listening" : ""} type="button" onClick={() => voiceState === "listening" ? recognitionRef.current?.stop() : beginVoice()} disabled={sending}>{voiceState === "listening" ? "Stop recording" : "Speak"}</button></div>
        <form id="message-form" className="composer" onSubmit={sendMessage}><textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Tell Genie what you are craving..." rows={1} maxLength={1200} aria-label="Message Genie" disabled={sending} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button type="submit" disabled={sending || !text.trim()} aria-label="Send message">Send</button><small>Review the transcript before sending. Enter sends; Shift + Enter adds a line.</small></form>
      </section>
      <aside className={`cart-panel ${cartOpen ? "mobile-open" : ""}`} aria-label="Your cart">
        <div className="cart-heading"><div><p className="eyebrow">YOUR ORDER</p><h2>Cart <span>{cart?.items.length ?? 0}</span></h2></div><button className="mobile-close" onClick={() => setCartOpen(false)}>Close</button></div>
        <section className="memory-panel" aria-label="Past order suggestions"><div><strong>Past order suggestions</strong><small>{memory?.cold_start ? "No confirmed orders to learn from yet" : `${memory?.source_order_count ?? 0} confirmed orders considered`}</small></div><button type="button" disabled={!memory || memorySaving} onClick={async () => { if (!memory) return; setMemorySaving(true); try { setMemory(await api<Memory>("/api/genie/preferences", { method: "PUT", body: JSON.stringify({ enabled: !memory.enabled }) })); } finally { setMemorySaving(false); } }}>{memory?.enabled ? "On" : "Off"}</button>{memory?.enabled && memory.source_order_count > 0 && <p>{memory.frequent_dishes[0]?.name ? `Often ordered: ${memory.frequent_dishes[0].name}. ` : ""}{memory.preferred_cuisines[0]?.name ? `Usually enjoys ${memory.preferred_cuisines[0].name}.` : "Suggestions still follow current restrictions."}</p>}{memory?.enabled && <button className="memory-reset" type="button" disabled={memorySaving} onClick={async () => { setMemorySaving(true); try { setMemory(await api<Memory>("/api/genie/preferences", { method: "PUT", body: JSON.stringify({ enabled: false, reset: true }) })); } finally { setMemorySaving(false); } }}>Forget past order suggestions</button>}</section>
        <CartContents cart={cart} onQuantity={setQuantity} />
        {review && <ReviewPanel review={review} stale={review.status === "requires_fresh_preview" || cart?.revision !== review.preview.cart_revision} onConfirm={() => void confirm(review.status === "awaiting_high_value_consent")} onRefresh={async () => { if (!conversation) return; await api(`/api/genie/conversations/${conversation.id}/review`, { method: "POST", body: "{}" }); await refresh(conversation.id); }} busy={sending} />}
        {order && <OrderPanel order={order} live={orderLive} onRefresh={async () => { const updated = await api<Order>(`/api/genie/orders/${order.order_id}`); setOrder(updated); }} onCancel={async () => { await api(`/api/genie/orders/${order.order_id}/cancel`, { method: "POST", body: "{}" }); const updated = await api<Order>(`/api/genie/orders/${order.order_id}`); setOrder(updated); }} />}
        {!review && !order && cart?.items.length ? <p className="cart-hint">Ask Genie to prepare a review when you’re ready. Nothing is ordered until you confirm.</p> : null}
        <p className="sim-note"><span>●</span> Simulated order · no restaurant is contacted</p>
      </aside>
    </div>
    <button className={`mobile-cart-tab ${order ? "has-order" : ""}`} onClick={() => setCartOpen(true)} aria-label={order ? `Track order ${order.status}` : "Open cart"}><span>{order ? `Track order · ${order.status.replaceAll("_", " ")}` : `Cart · ${cart?.items.length ?? 0}`}</span><b>{order ? "View" : money(cart?.grand_total_rupees ?? 0)}</b></button>
  </main>;
}

function CartContents({ cart, onQuantity }: { cart: Cart | null; onQuantity: (dish: string, quantity: number) => void }) {
  if (!cart?.items.length) return <div className="empty-cart"><span>○</span><strong>Your cart’s waiting</strong><p>Ask Genie to find something for you.</p></div>;
  return <><p className="restaurant-name">{cart.restaurant?.name}</p><div className="cart-items">{cart.items.map((item) => <div className="cart-item" key={item.dish_id}><div className="dish-symbol">✳</div><div className="dish-detail"><strong>{item.dish_name}</strong><small>{money(item.unit_price_rupees)} each</small></div><div className="qty"><button onClick={() => onQuantity(item.dish_id, item.quantity - 1)} disabled={item.quantity <= 1} aria-label={`Reduce ${item.dish_name}`}>−</button><span>{item.quantity}</span><button onClick={() => onQuantity(item.dish_id, item.quantity + 1)} aria-label={`Add ${item.dish_name}`}>+</button></div><b className="line-price">{money(item.line_total_rupees)}</b></div>)}</div><div className="cart-total"><span>Total</span><strong>{money(cart.grand_total_rupees)}</strong></div><div className="eta-row">Estimated delivery <b>{cart.estimated_delivery_minutes} min</b></div></>;
}

function ReviewPanel({ review, stale, onConfirm, onRefresh, busy }: { review: Review; stale: boolean; onConfirm: () => void; onRefresh: () => void; busy: boolean }) {
  return <section className={`review-box ${stale ? "stale" : ""}`}><div className="review-title"><span className="review-check">{stale ? "!" : "✓"}</span><div><strong>{stale ? "Cart changed" : review.status === "awaiting_high_value_consent" ? "One more confirmation" : "Review your order"}</strong><small>{stale ? "This preview no longer matches." : "Please check the details below."}</small></div></div>
    <div className="review-lines">{review.preview.items.map((item) => <div key={item.dish_id}><span>{item.quantity} × {item.dish_name}</span><b>{money(item.line_total_rupees)}</b></div>)}</div>
    <div className="review-total"><span>Total</span><strong>{money(review.preview.grand_total_rupees)}</strong></div>
    <p className="review-meta">About {review.preview.estimated_delivery_minutes} min · {review.preview.delivery_address.text}</p>
    {stale ? <><p className="stale-copy">This review no longer authorizes an order. Check the current cart and prepare a new review when ready.</p><button className="confirm-button" onClick={onRefresh} disabled={busy}>Review current cart</button></> : <button className="confirm-button" onClick={onConfirm} disabled={busy}>{busy ? "Checking…" : review.status === "awaiting_high_value_consent" ? `Confirm ${money(review.preview.grand_total_rupees)} order` : "Confirm and place order"}</button>}
    {review.preview.delivery_address.simulated && <small className="simulation-address">Delivery estimate uses a simulated city location.</small>}
  </section>;
}

function OrderPanel({ order, live, onRefresh, onCancel }: { order: Order; live: boolean; onRefresh: () => void; onCancel: () => void }) {
  const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
  const current = stages.indexOf(order.status);
  return <section className="order-box"><div className="order-top"><div><p className="eyebrow">YOUR ORDER</p><h3>{order.status === "DELIVERED" ? "Ready to enjoy" : "On its way"}</h3></div><span className="order-status">{order.status.replaceAll("_", " ")}</span></div><p className={`order-live ${live ? "connected" : ""}`}><span />{live ? "Live status updates" : "Reconnecting to order updates"}</p><div className="timeline">{stages.map((stage, index) => <div className={`timeline-step ${index <= current ? "done" : ""} ${index === current ? "now" : ""}`} key={stage}><span /><small>{stage.replaceAll("_", " ")}</small></div>)}</div><div className="order-receipt">{order.items?.map((item) => <div key={item.dish_id}><span>{item.quantity} × {item.dish_name}</span><b>{money(item.line_total_rupees)}</b></div>)}<strong>Total <span>{money(order.total_rupees)}</span></strong></div><button className="refresh-order" onClick={onRefresh}>Refresh order status</button>{["PLACED", "ACCEPTED"].includes(order.status) && <button className="cancel-order" onClick={onCancel}>Cancel this order</button>}<small className="simulation-address">Delivery status is simulated.</small></section>;
}

type GroupRecord = { group_id: string; city: string; budget_rupees: number | null; revision: number; role?: string; status?: string };
type GroupSnapshot = { group_id: string; revision: number; items: { dish_id: string; dish_name: string; quantity: number; unit_price_rupees: number; line_total_rupees: number; restaurant_id: string; restaurant_name: string; selected_by_name: string }[]; grand_total_rupees: number; estimated_delivery_minutes: number; delivery_address?: { text: string; simulated?: boolean }; budget_rupees: number | null; checkout_available: boolean };
type GroupReview = { confirmation_id: string; operation_id: string; expires_at: string; high_value_confirmation_required: boolean; preview: GroupSnapshot; checkout_available: true };
type GroupOrderReceipt = { status: "ORDER_PLACED"; order_id: string; total_rupees: number; estimated_delivery_minutes: number };
type GroupDish = { restaurant: { name: string }; dish: { id: string; name: string; price_rupees: number }; eta_minutes: number };

function GroupCartPanel({ profile, onClose }: { profile: Profile; onClose: () => void }) {
  const [groups, setGroups] = useState<GroupRecord[]>([]);
  const [selected, setSelected] = useState<GroupRecord | null>(null);
  const [snapshot, setSnapshot] = useState<GroupSnapshot | null>(null);
  const [pendingReview, setPendingReview] = useState<GroupReview | null>(null);
  const [highValueToken, setHighValueToken] = useState("");
  const [receipt, setReceipt] = useState<GroupOrderReceipt | null>(null);
  const [candidates, setCandidates] = useState<GroupDish[]>([]);
  const [invite, setInvite] = useState("");
  const [joinCode, setJoinCode] = useState("");
  const [search, setSearch] = useState("");
  const [dishId, setDishId] = useState("");
  const [quantity, setQuantity] = useState(1);
  const [budget, setBudget] = useState(profile.default_budget == null ? "" : String(profile.default_budget));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const refreshGroups = useCallback(async () => {
    const result = await api<{ items: GroupRecord[] }>("/api/groups");
    setGroups(result.items);
    return result.items;
  }, []);
  const openGroup = useCallback(async (group: GroupRecord) => {
    setBusy(true); setError("");
    try {
      const state = await api<GroupSnapshot>("/api/groups/" + encodeURIComponent(group.group_id));
      setSelected(group); setSnapshot(state); setInvite(""); setPendingReview(null); setHighValueToken(""); setReceipt(null);
    } catch { setError("This shared cart could not be opened. Refresh your list and try again."); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { queueMicrotask(() => { void refreshGroups().catch(() => setError("Shared carts are temporarily unavailable.")); }); }, [refreshGroups]);
  async function createGroup() {
    setBusy(true); setError("");
    try {
      const group = await api<GroupRecord>("/api/groups", { method: "POST", body: JSON.stringify({ budget_rupees: budget ? Number(budget) : null }) });
      group.role = "owner"; group.status = "open"; await refreshGroups(); await openGroup(group);
    } catch { setError("Could not create the shared cart. Check the spending limit and try again."); }
    finally { setBusy(false); }
  }
  async function createInvite() {
    if (!selected) return; setBusy(true); setError("");
    try {
      const result = await api<{ token: string; expires_at: string }>("/api/groups/" + encodeURIComponent(selected.group_id) + "/invitations", { method: "POST", body: "{}" });
      setInvite(result.token); setNotice("Invite expires " + new Date(result.expires_at).toLocaleString() + ".");
    } catch { setError("Could not create an invite. Only the owner can invite people."); }
    finally { setBusy(false); }
  }
  async function joinGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const result = await api<{ group_id: string }>("/api/groups/join", { method: "POST", body: JSON.stringify({ token: joinCode.trim() }) });
      const list = await refreshGroups(); const group = list.find(item => item.group_id === result.group_id);
      if (!group) throw new Error("Joined group was not returned");
      setJoinCode(""); await openGroup(group);
    } catch { setError("That invite is unavailable or belongs to another city."); }
    finally { setBusy(false); }
  }
  async function findDishes() {
    const query = new URLSearchParams({ city: profile.city, diet: profile.diet });
    if (profile.allergens.length) query.set("allergens", profile.allergens.join(","));
    setBusy(true); setError("");
    try {
      const result = await api<{ count: number; items: GroupDish[] }>("/api/catalogue/search?" + query);
      setCandidates(result.items.slice(0, 300)); setNotice(result.count + " eligible dishes available to explore.");
    } catch { setError("Eligible dishes could not be loaded. The shared cart is unchanged."); }
    finally { setBusy(false); }
  }
  async function addDish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selected || !dishId) return; setBusy(true); setError(""); setNotice("");
    try {
      const state = await api<GroupSnapshot>("/api/groups/" + encodeURIComponent(selected.group_id) + "/items", { method: "POST", body: JSON.stringify({ action: "add", dish_id: dishId, quantity, expected_revision: snapshot?.revision }) });
      setSnapshot(state); setSelected({ ...selected, revision: state.revision }); setDishId("");
      setPendingReview(null); setHighValueToken("");
    } catch {
      setError("That dish was not added. The current cart is unchanged.");
      try { setSnapshot(await api<GroupSnapshot>("/api/groups/" + encodeURIComponent(selected.group_id))); } catch { /* Keep the last known cart visible. */ }
    } finally { setBusy(false); }
  }
  async function clearMine() {
    if (!selected || !snapshot) return; setBusy(true); setError("");
    try {
      const state = await api<GroupSnapshot>("/api/groups/" + encodeURIComponent(selected.group_id) + "/items", { method: "POST", body: JSON.stringify({ action: "clear_mine", expected_revision: snapshot.revision }) });
      setSnapshot(state); setSelected({ ...selected, revision: state.revision });
      setPendingReview(null); setHighValueToken("");
    } catch { setError("Your items were not removed. Refresh to see the latest shared cart."); }
    finally { setBusy(false); }
  }
  async function leaveGroup() {
    if (!selected) return; setBusy(true); setError("");
    try { await api("/api/groups/" + encodeURIComponent(selected.group_id) + "/members/me", { method: "DELETE" }); setSelected(null); setSnapshot(null); await refreshGroups(); }
    catch { setError("Could not leave this shared cart."); }
    finally { setBusy(false); }
  }
  async function reviewGroupOrder() {
    if (!selected || selected.role !== "owner" || !snapshot?.items.length) return;
    setBusy(true); setError(""); setPendingReview(null); setHighValueToken("");
    try {
      const result = await api<GroupReview>(`/api/groups/${encodeURIComponent(selected.group_id)}/preview`, { method: "POST", body: "{}" });
      setPendingReview(result);
    } catch (reason) {
      setError((reason as Error).message === "GROUP_OWNER_REQUIRED" ? "Only the group owner can review this order." : "The group cart changed or is not ready. Refresh it and review again.");
      try { setSnapshot(await api<GroupSnapshot>(`/api/groups/${encodeURIComponent(selected.group_id)}`)); } catch { /* Preserve the last visible authoritative snapshot. */ }
    } finally { setBusy(false); }
  }
  async function acknowledgeHighValue() {
    if (!pendingReview) return;
    setBusy(true); setError("");
    try {
      const result = await api<{ high_value_confirmation_id: string }>("/api/group-orders/high-value-confirmation", { method: "POST", body: JSON.stringify({ confirmation_id: pendingReview.confirmation_id, acknowledged_total_rupees: pendingReview.preview.grand_total_rupees }) });
      setHighValueToken(result.high_value_confirmation_id); setNotice(`Separate high-value approval recorded for ${money(pendingReview.preview.grand_total_rupees)}. Place the order to finish.`);
    } catch {
      setPendingReview(null); setHighValueToken(""); setError("That review changed or expired. Open the latest group cart and review it again.");
    } finally { setBusy(false); }
  }
  async function placeGroupOrder() {
    if (!pendingReview || !selected || (pendingReview.high_value_confirmation_required && !highValueToken)) return;
    setBusy(true); setError("");
    const request = { confirmation_id: pendingReview.confirmation_id, ...(highValueToken ? { high_value_confirmation_id: highValueToken } : {}) };
    try {
      const result = await api<GroupOrderReceipt>("/api/group-orders/place", { method: "POST", body: JSON.stringify(request) });
      setReceipt(result); setSelected({ ...selected, status: "ordered" }); setPendingReview(null); setHighValueToken("");
    } catch (reason) {
      const failure = reason as Error & { status?: number; code?: string };
      if (failure.status) {
        setPendingReview(null); setHighValueToken("");
        setError(failure.code === "CART_CHANGED" || failure.code === "PROFILE_CHANGED" || failure.code === "ORDER_DETAILS_CHANGED"
          ? "The shared cart changed after this review. Review the current cart before ordering."
          : "The order could not be placed. The reviewed group cart remains available.");
        try { setSnapshot(await api<GroupSnapshot>(`/api/groups/${encodeURIComponent(selected.group_id)}`)); } catch { /* Keep the displayed snapshot until refresh succeeds. */ }
        return;
      }
      try {
        const result = await api<GroupOrderReceipt | { status: "NOT_PLACED" }>(`/api/group-orders/operations/${encodeURIComponent(pendingReview.operation_id)}`);
        if (result.status === "ORDER_PLACED") { setReceipt(result); setSelected({ ...selected, status: "ordered" }); setPendingReview(null); setHighValueToken(""); }
        else setError("We could not confirm the placement yet. Check this order status before starting another checkout.");
      } catch { setError("We could not confirm the placement yet. Check this order status before starting another checkout."); }
    } finally { setBusy(false); }
  }
  async function reconcileGroupOrder() {
    if (!pendingReview || !selected) return;
    setBusy(true); setError("");
    try {
      const result = await api<GroupOrderReceipt | { status: "NOT_PLACED" }>(`/api/group-orders/operations/${encodeURIComponent(pendingReview.operation_id)}`);
      if (result.status === "ORDER_PLACED") { setReceipt(result); setSelected({ ...selected, status: "ordered" }); setPendingReview(null); setHighValueToken(""); }
      else setError("No receipt is available yet. The original placement was not repeated; check again shortly.");
    } catch { setError("Order status is temporarily unavailable. The original placement was not repeated."); }
    finally { setBusy(false); }
  }
  const filtered = candidates.filter(item => (item.dish.name + " " + item.restaurant.name).toLowerCase().includes(search.toLowerCase())).slice(0, 40);
  const editing = selected?.status !== "ordered" && !receipt;
  return <div className="profile-backdrop group-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}><section className="group-dialog" role="dialog" aria-modal="true" aria-labelledby="group-title">
    <header className="group-dialog-head"><div><p className="eyebrow">ORDER TOGETHER</p><h2 id="group-title">Shared cart</h2><p>Everyone adds their own dishes. The owner reviews and places the simulated group order.</p></div><button type="button" onClick={onClose} aria-label="Close shared cart">×</button></header>
    {error && <p className="group-error" role="alert">{error}</p>}{notice && <p className="group-notice" role="status">{notice}</p>}
    {!selected ? <>
      <form className="group-create" onSubmit={event => { event.preventDefault(); void createGroup(); }}><label>Shared spending limit (₹)<input type="number" min="0" max="100000" value={budget} onChange={event => setBudget(event.target.value)} placeholder="Use your usual budget" /></label><button type="submit" disabled={busy}>Create shared cart</button></form>
      <form className="group-join" onSubmit={joinGroup}><label>Join with an invite code<input value={joinCode} onChange={event => setJoinCode(event.target.value)} minLength={32} maxLength={128} autoComplete="off" /></label><button type="submit" disabled={busy || joinCode.trim().length < 32}>Join</button></form>
      <div className="group-list"><strong>Your shared carts</strong>{groups.map(group => <button type="button" key={group.group_id} onClick={() => void openGroup(group)} disabled={busy}>{group.city} · {group.role === "owner" ? "Owner" : "Member"}{group.budget_rupees == null ? "" : " · " + money(group.budget_rupees) + " limit"}</button>)}{!groups.length && <small>No shared carts yet.</small>}</div>
    </> : <>
      <div className="group-summary"><strong>{selected.city} shared cart</strong><span>Revision {snapshot?.revision ?? selected.revision}</span><p>{snapshot?.items.length ?? 0} dishes · {money(snapshot?.grand_total_rupees ?? 0)}{snapshot?.budget_rupees == null ? "" : " of " + money(snapshot.budget_rupees)}</p></div>
      <div className="group-items">{snapshot?.items.map(item => <div key={item.selected_by_name + "-" + item.dish_id}><span><b>{item.dish_name}</b><small>{item.quantity} × {money(item.unit_price_rupees)} · added by {item.selected_by_name}</small></span><strong>{money(item.line_total_rupees)}</strong></div>)}{!snapshot?.items.length && <small>The shared cart is empty.</small>}</div>
      {editing && <button type="button" className="group-invite-button" disabled={busy || selected.role !== "owner"} onClick={() => void createInvite()}>{invite ? "Create another invite" : "Invite someone"}</button>}
      {invite && <div className="group-invite-code"><label>Share this one-time invite code<input readOnly value={invite} onFocus={event => event.currentTarget.select()} /></label><button type="button" onClick={() => { void navigator.clipboard?.writeText(invite); setNotice("Invite code copied."); }}>Copy</button></div>}
      {editing && <form className="group-find" onSubmit={event => { event.preventDefault(); void findDishes(); }}><label>Find an eligible dish<input value={search} onChange={event => setSearch(event.target.value)} placeholder="Type a dish or restaurant name" /></label><button type="submit" disabled={busy}>Find</button></form>}
      {editing && !!candidates.length && <form className="group-add" onSubmit={addDish}><label>Dish<select value={dishId} onChange={event => setDishId(event.target.value)} required><option value="">Choose a dish</option>{filtered.map(item => <option key={item.dish.id} value={item.dish.id}>{item.dish.name} · {item.restaurant.name} · {money(item.dish.price_rupees)} · {item.eta_minutes} min</option>)}</select></label><label>Qty<input type="number" min="1" max="20" value={quantity} onChange={event => setQuantity(Number(event.target.value))} /></label><button type="submit" disabled={busy || !dishId}>Add to shared cart</button></form>}
      <p className="group-checkout-note">Each member’s diet and allergen restrictions are checked against the catalogue. The owner reviews and places the complete group order.</p>
      {editing && selected.role === "owner" && <button type="button" className="group-invite-button" disabled={busy || !snapshot?.items.length} onClick={() => void reviewGroupOrder()}>Review group order</button>}
      {pendingReview && <section className="group-order-review" aria-label="Group order review"><h3>Review this group order</h3><div className="group-review-items">{pendingReview.preview.items.map(item => <p key={item.dish_id}><span>{item.quantity} × {item.dish_name}<small>{item.restaurant_name} · added by {item.selected_by_name}</small></span><b>{money(item.line_total_rupees)}</b></p>)}</div><p>{pendingReview.preview.estimated_delivery_minutes} min estimate</p><p>Deliver to: {pendingReview.preview.delivery_address?.text ?? "Owner’s saved address"}</p><strong>Total {money(pendingReview.preview.grand_total_rupees)}</strong>{pendingReview.high_value_confirmation_required && <p className="group-checkout-note">This total is above ₹2,000. A separate approval is required before placement.</p>}{pendingReview.high_value_confirmation_required && !highValueToken ? <button type="button" disabled={busy} onClick={() => void acknowledgeHighValue()}>Acknowledge {money(pendingReview.preview.grand_total_rupees)}</button> : <button type="button" className="group-invite-button" disabled={busy} onClick={() => void placeGroupOrder()}>Place group order</button>}{error.includes("confirm the placement") && <button type="button" disabled={busy} onClick={() => void reconcileGroupOrder()}>Check order status</button>}</section>}
      {receipt && <section className="group-order-review" role="status"><h3>Group order placed</h3><p>Order {receipt.order_id.slice(0, 8)} · {money(receipt.total_rupees)} · simulated delivery</p><button type="button" onClick={() => setReceipt(null)}>Close receipt</button></section>}
      {editing && <button type="button" className="group-leave-button" disabled={busy || !snapshot?.items.length} onClick={() => void clearMine()}>Remove my dishes</button>}{editing && selected.role !== "owner" && <button type="button" className="group-leave-button" disabled={busy} onClick={() => void leaveGroup()}>Leave shared cart</button>}
    </>}
    {busy && <p className="group-busy" role="status">Updating shared cart…</p>}
  </section></div>;
}

function ProfileEditor({ profile, onClose, onSave, onLogout }: { profile: Profile; onClose: () => void; onSave: () => Promise<void>; onLogout: () => void }) {
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget); setBusy(true); setError("");
    try { await api("/api/profile", { method: "PATCH", body: JSON.stringify({ name: form.get("name"), city: form.get("city"), address: form.get("address") || null,
      diet: form.get("diet"), allergens: form.getAll("allergens"), default_budget: Number(form.get("budget")) || null }) }); await onSave(); }
    catch { setError("We couldn’t save those changes. Please check your details and try again."); setBusy(false); }
  }
  return <div className="profile-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><section className="profile-dialog" role="dialog" aria-modal="true" aria-labelledby="profile-title"><div className="profile-dialog-head"><div><p className="eyebrow">YOUR DETAILS</p><h2 id="profile-title">Profile and food preferences</h2></div><button onClick={onClose} aria-label="Close profile">×</button></div><form onSubmit={save} className="profile-form"><label>Name<input name="name" required defaultValue={profile.name} /></label><label>City<input name="city" required defaultValue={profile.city} /></label><label>Delivery address<input name="address" defaultValue={profile.address ?? ""} /></label><div className="form-row"><label>Diet<select name="diet" defaultValue={profile.diet}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label><label>Usual spend ₹<input name="budget" type="number" min="0" defaultValue={profile.default_budget ?? ""} /></label></div><fieldset><legend>Avoid ingredients</legend>{["peanut", "tree_nut", "dairy", "egg", "gluten", "soy", "shellfish"].map((item) => <label className="check" key={item}><input type="checkbox" name="allergens" value={item} defaultChecked={profile.allergens.includes(item)} />{item.replace("_", " ")}</label>)}</fieldset><small className="profile-note">Ingredient details come from the listed catalogue. Cross-contamination information isn’t available.</small>{error && <p role="alert" className="form-error">{error}</p>}<button className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save preferences"}</button><button type="button" className="sign-out-button" onClick={onLogout}>Sign out</button></form></section></div>;
}

function ConversationHistory({ current, onOpen }: { current?: string; onOpen: (id: string) => void }) {
  const [items, setItems] = useState<Conversation[]>([]);
  useEffect(() => { void api<{ items: Conversation[] }>("/api/genie/conversations").then((data) => setItems(data.items)).catch(() => undefined); }, []);
  return <div className="history-popover"><strong>Your conversations</strong>{items.map((item) => <button className={item.id === current ? "selected" : ""} key={item.id} onClick={() => onOpen(item.id)}>{item.title || "A meal with Genie"}<small>{item.last_order ? `Order ${item.last_order.order_id.slice(0, 8)}` : "Open conversation"}</small></button>)}</div>;
}

function humanTool(tool?: string) {
  const names: Record<string, string> = { search_restaurants: "Finding meals", get_menu: "Checking a menu", add_to_cart: "Updating your cart", view_cart: "Checking your cart", preview_order: "Preparing your review", place_order: "Confirming your order", track_order: "Checking your order", cancel_order: "Updating your order" };
  return names[tool ?? ""] ?? "Checking details";
}
