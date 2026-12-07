import { CHAT_NOTE, arrivalLabel, minimizedLabel } from "@/lib/workshop/chat-copy";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { ArrowUp, ChevronDown, MessageCircle, X } from "lucide-react";
import {
  canRestart,
  reduceOrRestart,
  readCustomerChat,
  sendCustomerChat,
  startChat,
  type ChatAction,
  type ChatIntro,
  type ChatStage,
  type ChatState,
} from "@/lib/workshop/customer-chat";
import {
  announcementFor,
  answeredSince,
  arrivalLine,
  arrivalVisible,
  chatPlace,
  hasStandIn,
  customerLines,
  markArrival,
  readArrival,
  type ArrivalMark,
  type ChatPlace,
} from "@/lib/workshop/chat-arrival";
import { forgetStage, keepable, readKept, writeKept } from "@/lib/workshop/chat-keep";
import { personById } from "@/lib/workshop/people";
import { WEEK, type WeekId } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";

const UNREAD_DOT = "size-3 shrink-0 rounded-full bg-ink";
/* In the dark appearance the arriving bar on the Now card is a charcoal surface (`tile`, darker
 * than the `raised` card) set off by a light grey edge (`ink-3`, 5:1 on the card), with `ink`
 * words, so it stands out without a white block. Its unread dot breathes slowly (`styles.css`)
 * and stands still under reduced motion. The pill on the title row is inverted instead: an
 * outlined pill is easy to miss on black, and it sits on the page. The light appearance is
 * unchanged. */
const ARRIVAL_DOT = "dark:bg-canvas";
const ARRIVAL_DOT_RING = "dark:ring-ink";
const ARRIVAL_ROW =
  "dark:-mx-2 dark:-mb-3 dark:rounded-[14px] dark:border dark:border-ink-3 dark:bg-tile dark:px-3 dark:pb-3";
/* The Reply button rests on `raised` and the row is `tile`, which is ACTION's own hover fill, so
 * on the row it lightens to `line` and takes the light edge. */
const ARRIVAL_ROW_ACTION = "dark:hover:border-ink-3 dark:hover:bg-line";
const ARRIVAL_PILL_FACE = "dark:border-ink dark:bg-ink dark:text-canvas dark:group-hover:bg-ink-2";
const CHIP =
  "absolute -top-[18px] right-3 z-10 inline-flex min-h-9 items-center gap-1.5 rounded-pill bg-ink px-3 text-sm font-semibold text-canvas shadow-lift hover:bg-ink-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

type Feed = { ready: boolean; run: string | null };
type Chats = Record<string, ChatState>;
type ChatsAction = { key: string; intro: ChatIntro; action: ChatAction };
type Stages<T> = Record<ChatStage, T>;

/** One conversation per stage and run: the reducer starts it from the intro on first use. */
function chatsReducer(chats: Chats, { key, intro, action }: ChatsAction): Chats {
  return { ...chats, [key]: reduceOrRestart(chats[key] ?? startChat(intro), action, intro) };
}

type Arrival = { intro: ChatIntro; portrait: string; onOpen: () => void; onDismiss: () => void };

type ChatContext = {
  intros: Stages<ChatIntro | null>;
  open: boolean;
  stage: ChatStage;
  place: ChatPlace;
  /** The customer's arrival while it shows unread, or null. */
  arrival: Arrival | null;
  /** The sheet is open but folded away: the Now card or the header pill stands in for it. */
  minimized: boolean;
  /** The customer answered since the sheet was minimized. */
  unread: boolean;
  portrait: string;
  setPill: (element: HTMLButtonElement | null) => void;
  /** Moves focus to the page anchor, for a focused arrival that is about to unmount. */
  park: () => void;
  want: (stage: ChatStage) => () => void;
  setChip: (stage: ChatStage, element: HTMLButtonElement | null) => void;
  openFrom: (stage: ChatStage) => void;
};
const Context = createContext<ChatContext | null>(null);

function browserStore(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** The intro when the chat is on and ready for this stage, read once the stage is wanted (a chip
 * is on the page, or the arrival may show its row or pill) and kept while the page stays on this
 * run. */
function useStageIntro(lab: WeekId, stage: ChatStage, feed: Feed, wanted: boolean) {
  const [found, setFound] = useState<{ key: string; intro: ChatIntro } | null>(null);
  const key = `${lab}-${stage}-${feed.run}`;
  const current = found?.key === key ? found.intro : null;
  const have = current !== null;
  useEffect(() => {
    if (!feed.ready || !wanted || have) return;
    let waiting = true;
    void readCustomerChat(lab, stage).then((intro) => {
      if (waiting && intro) setFound({ key, intro });
    });
    return () => {
      waiting = false;
    };
  }, [lab, stage, feed.ready, wanted, have, key]);
  return feed.ready ? current : null;
}

/** The optional chat with the lab's customer, mounted once on the lab page. It holds the one
 * sheet and each conversation, so the chip on the Now card (`CustomerChatChip`), the arrival and
 * the header pill (`CustomerChatPill`) open the same sheet and the same messages. The open sheet
 * floats over the page's lower right, so using it moves no control; minimizing it leaves nothing
 * floating: the Now card's chip or the header pill reads "Talk to <name>" and keeps the
 * conversation. It draws nothing until the backend says the chat is on and ready for the stage,
 * and it never gates a step. When Customer impact's chat becomes ready, the arrival brings the
 * customer's opening into the page's flow (`chat-arrival.ts`): a row on the Now card, or the
 * header pill on a task without that card. The incident's conversation ends with the incident:
 * expanded on Return to customer once that conversation is ready, the folded sheet opens it
 * instead, and a message the backend no longer takes closes the conversation and offers the
 * Return one. */
export function CustomerChatProvider({
  lab,
  impact,
  receipt,
  task,
  children,
}: {
  lab: WeekId;
  /** Customer impact's chat is ready once the incident is confirmed for the run. */
  impact: Feed;
  /** Return to customer's chat is ready once the run has a receipt. */
  receipt: Feed;
  /** The open task: it decides whether the arrival is a row on the Now card or a header pill. */
  task: string | null;
  children: ReactNode;
}) {
  const person = personById(WEEK.find((item) => item.id === lab)!.map_scene.lead_person_id)!;
  const [wanted, setWanted] = useState<Stages<number>>({ impact: 0, return: 0 });
  const [mark, setMark] = useState<{ run: string; mark: ArrivalMark | null } | null>(null);
  const impactMayArrive = mark !== null && mark.run === impact.run && mark.mark !== "seen";
  const impactIntro = useStageIntro(lab, "impact", impact, wanted.impact > 0 || impactMayArrive);
  const returnIntro = useStageIntro(lab, "return", receipt, wanted.return > 0);
  const intros: Stages<ChatIntro | null> = { impact: impactIntro, return: returnIntro };
  const [stage, setStage] = useState<ChatStage>("impact");
  const [open, setOpen] = useState(false);
  const [folded, setFolded] = useState<number | null>(null);
  const minimized = folded !== null;
  const [chats, dispatch] = useReducer(chatsReducer, {});
  const [draft, setDraft] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const chips = useRef<Stages<HTMLButtonElement | null>>({ impact: null, return: null });
  const pill = useRef<HTMLButtonElement | null>(null);
  const anchor = useRef<HTMLSpanElement>(null);
  const arrivedRun = useRef<string | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const heading = useId();

  // This browser's mark for the run, read once the run is known.
  useEffect(() => {
    setMark(
      impact.run ? { run: impact.run, mark: readArrival(browserStore(), lab, impact.run) } : null,
    );
  }, [lab, impact.run]);
  const marked = mark !== null && mark.run === impact.run ? mark : null;
  const barVisible =
    marked !== null &&
    arrivalVisible({
      intro: impactIntro,
      mark: marked.mark,
      sheetOpen: open,
      receipt: receipt.ready,
    });
  const settle = useCallback(
    (next: ArrivalMark) => {
      if (!impact.run) return;
      markArrival(browserStore(), lab, impact.run, next);
      setMark({ run: impact.run, mark: next });
    },
    [lab, impact.run],
  );
  // The first time the arrival shows for a run it is announced once, politely; one that returns
  // after a reload is not announced again.
  useEffect(() => {
    if (!barVisible || !impactIntro || !impact.run || arrivedRun.current === impact.run) return;
    arrivedRun.current = impact.run;
    setAnnouncement(announcementFor(impactIntro.customer.name, marked?.mark ?? null));
    if (marked?.mark === null) settle("notified");
  }, [barVisible, impactIntro, impact.run, marked, settle]);

  // A conversation this browser kept for the run comes back after a reload, once the stage's
  // intro is known (`chat-keep.ts`). The incident's conversation is over once the run has a
  // receipt, so it is not brought back, and what was kept of it goes.
  const restored = useRef(new Set<string>());
  useEffect(() => {
    const store = browserStore();
    const stages: [ChatStage, ChatIntro | null, string | null][] = [
      ["impact", impactIntro, impact.run],
      ["return", returnIntro, receipt.run],
    ];
    for (const [which, intro, run] of stages) {
      const chatKey = `${which}-${run}`;
      if (!intro || !run || restored.current.has(chatKey)) continue;
      restored.current.add(chatKey);
      if (receipt.ready && which === "impact") continue;
      const found = readKept(store, lab, chatKey);
      if (found) dispatch({ key: chatKey, intro, action: { type: "resume", kept: found } });
    }
  }, [lab, impactIntro, returnIntro, impact.run, receipt.run, receipt.ready]);
  useEffect(() => {
    const store = browserStore();
    for (const [chatKey, chat] of Object.entries(chats)) {
      if (receipt.ready && chatKey.startsWith("impact-")) continue;
      writeKept(store, lab, chatKey, keepable(chat));
    }
    // The run has a receipt: no incident conversation of any run stays in this browser.
    if (receipt.ready) forgetStage(store, lab, "impact");
  }, [lab, chats, receipt.ready]);

  const sheetIntro = intros[stage];
  const sheetRun = stage === "impact" ? impact.run : receipt.run;
  const key = `${stage}-${sheetRun}`;
  const state = sheetIntro ? (chats[key] ?? startChat(sheetIntro)) : null;
  const shown = open && sheetIntro !== null && state !== null;
  const returnNext = stage === "impact" && returnIntro !== null;
  const unread = shown && answeredSince(state.lines, folded);
  const place = chatPlace(task);

  const closeSheet = useCallback(() => {
    setOpen(false);
    const chip = chips.current[stage];
    if (chip?.isConnected) chip.focus();
    else anchor.current?.focus({ preventScroll: true });
  }, [stage]);
  // The incident is over once the run has a receipt: the incident's conversation closes, whether
  // the sheet is open or minimized, and Return to customer's own chat is the way to the customer.
  const incidentOver = receipt.ready && stage === "impact";
  useEffect(() => {
    if (!incidentOver) return;
    setOpen(false);
    setFolded(null);
  }, [incidentOver]);
  // While the sheet floats over the page's lower right, the task column leaves room under its
  // last control (`[data-chat-sheet]` in `styles.css`), so every action can be scrolled clear.
  const floating = shown && !minimized;
  useEffect(() => {
    if (!floating) return;
    document.documentElement.dataset.chatSheet = "open";
    return () => {
      delete document.documentElement.dataset.chatSheet;
    };
  }, [floating]);
  // Minimizing hides the sheet, which held focus: it goes to what stands in for the sheet.
  useEffect(() => {
    if (!minimized) return;
    const stand = chips.current[stage]?.isConnected ? chips.current[stage] : pill.current;
    stand?.focus({ preventScroll: true });
  }, [minimized, stage]);
  // Esc closes the sheet while it shows. A minimized sheet is out of sight: Esc pressed in the
  // editor or a menu then is not the chat's, and closing it would take the pill and the focus.
  useEffect(() => {
    if (!open || minimized) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeSheet();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, minimized, closeSheet]);
  useEffect(() => {
    if (shown && !minimized && state?.phase === "ready") box.current?.focus();
  }, [shown, minimized, state?.phase]);

  const openFrom = useCallback(
    (next: ChatStage) => {
      if (next !== stage) setDraft("");
      setStage(next);
      setOpen(true);
      setFolded(null);
      if (next === "impact") {
        settle("seen");
        setAnnouncement("");
      }
    },
    [stage, settle],
  );
  const dismiss = useCallback(() => {
    settle("seen");
    setAnnouncement("");
    anchor.current?.focus({ preventScroll: true });
  }, [settle]);
  const park = useCallback(() => anchor.current?.focus({ preventScroll: true }), []);
  const want = useCallback((wantedStage: ChatStage) => {
    setWanted((was) => ({ ...was, [wantedStage]: was[wantedStage] + 1 }));
    return () => setWanted((was) => ({ ...was, [wantedStage]: was[wantedStage] - 1 }));
  }, []);
  const setChip = useCallback((chipStage: ChatStage, element: HTMLButtonElement | null) => {
    chips.current[chipStage] = element;
  }, []);
  const setPill = useCallback((element: HTMLButtonElement | null) => {
    pill.current = element;
  }, []);
  const arrival = useMemo<Arrival | null>(
    () =>
      barVisible && impactIntro
        ? {
            intro: impactIntro,
            portrait: person.portrait,
            onOpen: () => openFrom("impact"),
            onDismiss: dismiss,
          }
        : null,
    [barVisible, impactIntro, person.portrait, openFrom, dismiss],
  );
  const context = useMemo<ChatContext>(
    () => ({
      intros: { impact: impactIntro, return: returnIntro },
      open,
      stage,
      place,
      arrival,
      minimized: shown && minimized,
      unread,
      portrait: person.portrait,
      setPill,
      park,
      want,
      setChip,
      openFrom,
    }),
    [
      impactIntro,
      returnIntro,
      open,
      stage,
      place,
      arrival,
      shown,
      minimized,
      unread,
      person.portrait,
      setPill,
      park,
      want,
      setChip,
      openFrom,
    ],
  );

  /** A message typed in the box leaves it once answered, and goes back into it unanswered. A
   * tapped suggestion never takes the participant's own words out of the box: it goes into the
   * box unanswered only when the box is empty. */
  async function send(text: string, fromBox: boolean) {
    if (!sheetIntro || !state || state.phase !== "ready" || !text.trim()) return;
    dispatch({ key, intro: sheetIntro, action: { type: "send", text } });
    const answer = await sendCustomerChat(lab, stage, state.conversationId, text.trim());
    dispatch({ key, intro: sheetIntro, action: { type: "answer", answer } });
    if (answer.state === "reply" && fromBox) setDraft("");
    else if (answer.state === "unavailable")
      setDraft((box) => (fromBox || !box.trim() ? text.trim() : box));
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    void send(draft, true);
  }

  return (
    <Context.Provider value={context}>
      {children}
      <span ref={anchor} tabIndex={-1} className="sr-only outline-none" />
      <div role="status" data-customer-chat-announcement className="sr-only">
        {announcement}
      </div>
      {sheetIntro && state
        ? createPortal(
            <div
              role="dialog"
              aria-labelledby={heading}
              data-customer-chat-sheet
              data-chat-stage={stage}
              data-chat-phase={state.phase}
              data-chat-minimized={minimized || undefined}
              hidden={!open || minimized}
              className="fixed bottom-5 right-5 z-[70] flex max-h-(--chat-sheet-height) w-[min(23rem,calc(100vw-2.5rem))] flex-col overflow-y-auto overscroll-contain rounded-[22px] bg-raised text-ink shadow-[0_18px_50px_rgb(0_0_0/0.35)]"
            >
              <header className="flex items-center gap-3 bg-tile px-4 py-3">
                <img
                  src={person.portrait}
                  alt=""
                  className="size-10 shrink-0 rounded-full object-cover"
                />
                <div className="min-w-0 flex-1">
                  <h2 id={heading} className="truncate text-base leading-tight font-semibold">
                    {sheetIntro.customer.full_name}
                  </h2>
                  <p className="truncate text-xs text-ink-2">Simulated customer</p>
                </div>
                <button
                  type="button"
                  className={ICON}
                  data-customer-chat-minimize
                  aria-label="Minimize chat"
                  onClick={() =>
                    hasStandIn(task, stage) ? setFolded(customerLines(state.lines)) : closeSheet()
                  }
                >
                  <ChevronDown size={18} aria-hidden="true" />
                </button>
                <button type="button" className={ICON} aria-label="Close chat" onClick={closeSheet}>
                  <X size={18} aria-hidden="true" />
                </button>
              </header>
              <div className="flex min-h-0 flex-1 flex-col">
                <Conversation
                  state={state}
                  stage={stage}
                  name={sheetIntro.customer.name}
                  portrait={person.portrait}
                  visible={open && !minimized}
                />
                <ChatControls
                  state={state}
                  intro={sheetIntro}
                  draft={draft}
                  onDraft={setDraft}
                  onSubmit={submit}
                  onPick={(text) => void send(text, false)}
                  onReturn={returnNext ? () => openFrom("return") : null}
                  onRestart={() =>
                    dispatch({
                      key,
                      intro: sheetIntro,
                      action: {
                        type: "start",
                        intro: { ...sheetIntro, conversations_left: state.left },
                      },
                    })
                  }
                  box={box}
                />
              </div>
            </div>,
            document.body,
          )
        : null}
    </Context.Provider>
  );
}

/** The chip on the top right corner of the customer's Now card. It opens the lab's one chat
 * sheet, and draws only when the chat is on and ready for this stage. While the sheet is
 * minimized it stands in for it, with an unread dot once the customer has answered. While the
 * arrival shows as a row on the card (`CustomerChatArrivalRow`), the row is the way in instead. */
export function CustomerChatChip({ stage }: { stage: ChatStage }) {
  const chat = useContext(Context);
  const want = chat?.want;
  const setChip = chat?.setChip;
  useEffect(() => want?.(stage), [want, stage]);
  const attach = useCallback(
    (element: HTMLButtonElement | null) => setChip?.(stage, element),
    [setChip, stage],
  );
  const intro = chat?.intros[stage] ?? null;
  if (!chat || !intro || (chat.arrival && chat.place === "card")) return null;
  return (
    <button
      ref={attach}
      type="button"
      data-customer-chat-open
      data-chat-minimized={(chat.minimized && chat.stage === stage) || undefined}
      aria-haspopup="dialog"
      aria-expanded={chat.open && chat.stage === stage && !chat.minimized}
      className={CHIP}
      onClick={() => chat.openFrom(stage)}
    >
      <MessageCircle size={16} aria-hidden="true" />
      Talk to {intro.customer.name}
      {chat.minimized && chat.stage === stage && chat.unread ? <UnreadDot /> : null}
    </button>
  );
}

function UnreadDot() {
  return (
    <>
      <i
        data-customer-chat-unread
        aria-hidden="true"
        className={`${UNREAD_DOT} ring-2 ring-canvas`}
      />
      <span className="sr-only">Unread message</span>
    </>
  );
}

/** Dismisses on Escape while focus is inside the arrival, as the arrival always has. */
function dismissOnEscape(onDismiss: () => void) {
  return (event: React.KeyboardEvent) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    onDismiss();
  };
}

/** The customer's message as it arrives on a task that shows the Now card: a row under the card's
 * text, set off by a hairline, with an unread dot, the opening in full and a Reply button. It
 * takes no focus and opens the sheet only when pressed; dismissing it, or Esc while it has focus,
 * keeps it away for the run. */
export function CustomerChatArrivalRow() {
  const chat = useContext(Context);
  if (!chat?.arrival || chat.place !== "card") return null;
  return <ArrivalRow arrival={chat.arrival} park={chat.park} />;
}

/** A focused arrival that unmounts (another task, the sheet opening) would drop focus to the
 * page's body: it goes to the chat's anchor instead. */
function useParkFocus(box: React.RefObject<HTMLElement | null>, park: () => void) {
  useLayoutEffect(() => {
    const node = box.current;
    return () => {
      if (node?.contains(document.activeElement)) park();
    };
  }, [box, park]);
}

function ArrivalRow({ arrival, park }: { arrival: Arrival; park: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  useParkFocus(box, park);
  const { intro, onOpen, onDismiss } = arrival;
  const { name, message } = arrivalLine(intro);
  return (
    <div
      ref={box}
      data-customer-chat-arrival="card"
      onKeyDown={dismissOnEscape(onDismiss)}
      className={`chat-arrive flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-3 ${ARRIVAL_ROW}`}
    >
      <i data-customer-chat-unread aria-hidden="true" className={`${UNREAD_DOT} mt-1 self-start`} />
      <p className="min-w-0 flex-1 basis-60 text-sm leading-snug">
        <span className="font-semibold">{name} sent a message</span>
        <span className="sr-only">, a simulated customer. Unread.</span>
        <span className="mt-0.5 block text-ink-2">{message}</span>
      </p>
      <button
        type="button"
        data-customer-chat-arrival-open
        className={`${ACTION} ${ARRIVAL_ROW_ACTION}`}
        onClick={onOpen}
      >
        Reply to {name}
      </button>
      <button type="button" className={ICON} aria-label="Dismiss message" onClick={onDismiss}>
        <X size={18} aria-hidden="true" />
      </button>
    </div>
  );
}

/** The header pill: the customer's portrait and, where its slot has room, one line of words. The
 * button is 44 px tall to press and sits in a 28 px slot, the height of the title's own line, so
 * it adds nothing to the header's height; `PILL_FACE` draws it 36 px tall inside. The words show
 * once the slot is 14 rem wide and the dismiss control once it is 5.25 rem wide, the 38 px
 * portrait and its own 44 px. A narrower slot shows the portrait alone: pressing it opens the
 * chat, which clears the unread mark, and Esc on it dismisses the message. */
const PILL =
  "group inline-flex h-11 max-w-60 min-w-0 items-center rounded-pill text-sm font-semibold text-ink focus-visible:outline-2 focus-visible:outline-focus";
const PILL_FACE =
  "inline-flex h-9 min-w-0 items-center gap-2 rounded-pill border border-line-strong bg-raised p-1 transition-colors group-hover:bg-tile @min-[14rem]/chat:pr-3";
const PILL_WORDS = "hidden min-w-0 truncate @min-[14rem]/chat:inline";
/** The pill's dismiss control: 44 px to press, drawn as a 36 px round. */
const PILL_ICON =
  "group hidden size-11 shrink-0 items-center justify-center rounded-full text-ink-2 focus-visible:outline-2 focus-visible:outline-focus @min-[5.25rem]/chat:inline-flex";
const PILL_ICON_FACE =
  "inline-flex size-9 items-center justify-center rounded-full transition-colors group-hover:bg-tile group-hover:text-ink";

/** The customer's place on the lab's title row, between the title with its promise and the
 * controls: on a task without the Now card, their arriving message as a pill ("<name> sent a
 * message", with a dismiss control), or, once the sheet is minimized, "Talk to <name>" with an
 * unread dot after an answer. From 1024 px the slot is always there, 44 px at the least and as
 * wide as the row has room for, whether or not it holds a pill: the header is laid out the same
 * with and without one, so nothing moves when a message arrives or is dismissed, nothing is
 * covered, and the promise stays in view. A narrow slot shows the portrait alone. */
export function CustomerChatPill() {
  const chat = useContext(Context);
  let inner: ReactNode = null;
  if (chat && chat.place === "header") {
    const name = chat.intros.impact?.customer.name ?? chat.intros[chat.stage]?.customer.name ?? "";
    if (chat.arrival) inner = <ArrivalPill arrival={chat.arrival} name={name} chat={chat} />;
    else if (chat.minimized) inner = <MinimizedPill name={name} chat={chat} />;
  }
  return (
    <div
      data-customer-chat-slot
      className={`@container/chat h-7 min-w-11 flex-1 basis-0 items-center ${inner ? "flex" : "hidden lg:flex"}`}
    >
      {inner}
    </div>
  );
}

function MinimizedPill({ name, chat }: { name: string; chat: ChatContext }) {
  const sentence = minimizedLabel(name, chat.unread);
  return (
    <button
      ref={chat.setPill}
      type="button"
      data-customer-chat-open
      data-chat-minimized
      aria-haspopup="dialog"
      aria-expanded={false}
      aria-label={sentence}
      title={sentence}
      className={PILL}
      onClick={() => chat.openFrom(chat.stage)}
    >
      <span className={PILL_FACE}>
        <PillFace portrait={chat.portrait} dot={chat.unread} />
        <span className={PILL_WORDS}>Talk to {name}</span>
      </span>
    </button>
  );
}

function PillFace({
  portrait,
  dot,
  arrival = false,
}: {
  portrait: string;
  dot: boolean;
  /** Drawn on the arriving bar, which is inverted in the dark appearance. */
  arrival?: boolean;
}) {
  return (
    <span className="relative shrink-0">
      <img src={portrait} alt="" className="size-7 rounded-full object-cover" />
      {dot ? (
        <i
          data-customer-chat-unread
          aria-hidden="true"
          className={`${UNREAD_DOT} absolute -top-0.5 -right-0.5 ring-2 ring-raised ${arrival ? `${ARRIVAL_DOT} ${ARRIVAL_DOT_RING}` : ""}`}
        />
      ) : null}
    </span>
  );
}

function ArrivalPill({
  arrival,
  name,
  chat,
}: {
  arrival: Arrival;
  name: string;
  chat: ChatContext;
}) {
  const box = useRef<HTMLDivElement>(null);
  useParkFocus(box, chat.park);
  const sentence = arrivalLabel(name);
  return (
    <div
      ref={box}
      data-customer-chat-arrival="pill"
      onKeyDown={dismissOnEscape(arrival.onDismiss)}
      className="chat-arrive inline-flex max-w-full min-w-0 items-center"
    >
      <button
        ref={chat.setPill}
        type="button"
        data-customer-chat-arrival-open
        aria-label={sentence}
        title={`${name} sent a message`}
        onClick={arrival.onOpen}
        className={PILL}
      >
        <span className={`${PILL_FACE} ${ARRIVAL_PILL_FACE}`}>
          <PillFace portrait={arrival.portrait} dot arrival />
          <span className={PILL_WORDS}>{name} sent a message</span>
        </span>
      </button>
      <button
        type="button"
        className={PILL_ICON}
        aria-label="Dismiss message"
        onClick={arrival.onDismiss}
      >
        <span className={PILL_ICON_FACE}>
          <X size={18} aria-hidden="true" />
        </span>
      </button>
    </div>
  );
}

/** A round, borderless control in the sheet's header: 44 px to press, quiet until hovered. */
const ICON =
  "inline-flex size-11 shrink-0 items-center justify-center rounded-full text-ink-2 transition-colors hover:bg-raised hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";
const NOTE = "mx-auto max-w-[32ch] text-center text-xs leading-snug text-ink-3";
const CLOSED: Record<ChatStage, string> = {
  impact: "This conversation ended with the incident.",
  return: "This conversation was about an earlier run.",
};

function Conversation({
  state,
  stage,
  name,
  portrait,
  visible,
}: {
  state: ChatState;
  stage: ChatStage;
  name: string;
  portrait: string;
  /** The sheet shows. A hidden sheet has no height to scroll, so the log scrolls again once it
   * shows: a reply that came while it was minimized is then in view. */
  visible: boolean;
}) {
  const log = useRef<HTMLDivElement>(null);
  // Shown again with nothing new, the log stays where the reader left it; with a new line, or a
  // line that came while it was hidden, it goes to the newest.
  const scrolledFor = useRef<string | null>(null);
  const latest = `${state.lines.length}-${state.phase}`;
  useLayoutEffect(() => {
    if (!visible || !log.current || scrolledFor.current === latest) return;
    scrolledFor.current = latest;
    log.current.scrollTop = log.current.scrollHeight;
  }, [latest, visible]);
  const lines = state.pending
    ? [...state.lines, { from: "you" as const, text: state.pending }]
    : state.lines;
  const face = <img src={portrait} alt="" className="size-7 shrink-0 rounded-full object-cover" />;
  return (
    <div
      ref={log}
      role="log"
      aria-live="polite"
      aria-label={`Conversation with ${name}`}
      data-customer-chat-log
      className="flex min-h-0 flex-1 flex-col gap-2 relative overflow-y-auto px-4 pt-4 pb-2"
    >
      <p data-customer-chat-label className={`${NOTE} mb-2`}>
        {CHAT_NOTE}
      </p>
      {lines.map((line, index) =>
        line.from === "you" ? (
          <p
            key={index}
            data-chat-from="you"
            className="max-w-[80%] self-end rounded-[18px] rounded-br-md bg-ink px-3.5 py-2 text-sm leading-snug text-canvas"
          >
            <span className="sr-only">You: </span>
            {line.text}
          </p>
        ) : (
          <div key={index} className="flex max-w-[88%] items-end gap-2 self-start">
            {face}
            <p
              data-chat-from={line.from}
              className="rounded-[18px] rounded-bl-md bg-tile px-3.5 py-2 text-sm leading-snug"
            >
              <span className="sr-only">{name}: </span>
              {line.text}
            </p>
          </div>
        ),
      )}
      {state.phase === "waiting" ? (
        <div data-chat-replying className="flex items-end gap-2 self-start">
          {face}
          <p className="flex items-center gap-1 rounded-[18px] rounded-bl-md bg-tile px-3.5 py-3">
            <span className="sr-only">{name} is replying</span>
            {[0, 1, 2].map((dot) => (
              <i
                key={dot}
                aria-hidden="true"
                className="chat-dot size-1.5 rounded-full bg-ink-3"
                style={{ animationDelay: `${dot * 160}ms` }}
              />
            ))}
          </p>
        </div>
      ) : null}
      {state.phase === "unavailable" ? (
        <p data-chat-unavailable className={NOTE}>
          {name} is not available right now.
        </p>
      ) : null}
      {state.phase === "closed" ? (
        <p data-chat-closed className={NOTE}>
          {CLOSED[stage]}
        </p>
      ) : null}
      {state.phase === "limit" ? (
        <p data-chat-limit className={NOTE}>
          This run has no more conversations with {name}.
        </p>
      ) : null}
    </div>
  );
}

function ChatControls({
  state,
  intro,
  draft,
  onDraft,
  onSubmit,
  onPick,
  onReturn,
  onRestart,
  box,
}: {
  state: ChatState;
  intro: ChatIntro;
  draft: string;
  onDraft: (text: string) => void;
  onSubmit: (event: FormEvent) => void;
  onPick: (text: string) => void;
  /** Opens the Return conversation, offered once the incident's conversation has closed. */
  onReturn: (() => void) | null;
  onRestart: () => void;
  box: React.RefObject<HTMLInputElement | null>;
}) {
  if (state.phase === "closed")
    return onReturn ? (
      <div className="flex justify-center px-4 pt-1 pb-4">
        <button type="button" data-chat-return className={ACTION} onClick={onReturn}>
          Talk to {intro.customer.name}
        </button>
      </div>
    ) : null;
  if (state.phase === "unavailable" || state.phase === "limit") return null;
  if (state.phase === "ended")
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 pt-1 pb-4">
        <p className="text-sm text-ink-2">This conversation is over.</p>
        {canRestart(state) ? (
          <button type="button" data-chat-restart className={ACTION} onClick={onRestart}>
            Start again
          </button>
        ) : null}
      </div>
    );
  const waiting = state.phase === "waiting";
  return (
    <div className="flex shrink-0 flex-col gap-2 px-4 pt-1 pb-3">
      {state.suggestions.length && !waiting ? (
        <div
          role="group"
          aria-label="Suggested replies"
          className="flex flex-col items-end gap-1.5"
        >
          <p className="pr-1 text-xs text-ink-3">Tap a reply, or write your own</p>
          {state.suggestions.map((text) => (
            <button
              key={text}
              type="button"
              data-chat-suggestion
              className="min-h-11 max-w-[88%] rounded-[18px] bg-line px-3.5 py-2 text-left text-sm leading-snug text-ink transition-colors hover:bg-line-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              onClick={() => onPick(text)}
            >
              {text}
            </button>
          ))}
        </div>
      ) : null}
      <form onSubmit={onSubmit} className="mt-1 flex items-center gap-2">
        <label htmlFor="customer-chat-message" className="sr-only">
          Your message
        </label>
        <input
          id="customer-chat-message"
          ref={box}
          type="text"
          data-customer-chat-input
          autoComplete="off"
          maxLength={intro.message_chars}
          readOnly={waiting}
          aria-busy={waiting || undefined}
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          placeholder="Message"
          className="min-h-11 min-w-0 flex-1 rounded-full bg-tile px-4 text-sm text-ink placeholder:text-ink-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        />
        <button
          type="submit"
          aria-label="Send"
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-full bg-ink text-canvas transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-30"
          disabled={waiting || !draft.trim()}
        >
          <ArrowUp size={18} aria-hidden="true" />
        </button>
      </form>
      <p role="status" data-chat-notice className="sr-only">
        {state.notice}
      </p>
      <p aria-hidden={state.notice ? true : undefined} className="text-center text-xs text-ink-3">
        {state.notice ?? `${state.turnsUsed} of ${state.turnsMax} messages used`}
      </p>
    </div>
  );
}
