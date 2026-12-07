import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { CircleAlert, CircleCheck, FolderOpen } from "lucide-react";
import { TONE, type Tone } from "@/lib/status-tone";
import { Route as RootRoute } from "@/routes/__root";
import type { WorkspaceFile } from "@/lib/workshop/relay-contract";
import type { WeekId } from "@/lib/workshop/week";
import {
  failureMessage,
  LOAD_BUTTON,
  loadWorkspaceFile,
  richSegments,
  SIGNED_OUT,
  validationMessage,
  type LoaderMessage,
  type WorkspaceBody,
} from "@/lib/workshop/workspace-files";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { ACTION, PRIMARY } from "./control-styles";

/** A loader message, with control names in bold and files or commands as code. */
export function RichText({ message }: { message: LoaderMessage }) {
  if (!message.rich) return <>{message.text}</>;
  return (
    <>
      {richSegments(message.text).map((part, index) =>
        part.kind === "name" ? (
          <strong key={index}>{part.text}</strong>
        ) : part.kind === "code" ? (
          <code key={index} className="break-words">
            {part.text}
          </code>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

/** Each loader tone's meaning. A finished load claims nothing, so it reads neutral; only a
 * receipt's own verdict is proven or a failure. */
const LOADER_TONE: Record<LoaderMessage["tone"], Tone> = {
  done: "neutral",
  proven: "proven",
  warning: "warn",
  fail: "fail",
};

/** A message whose words carry its meaning; the colour and icon only repeat it. */
export function LoaderNote({ message }: { message: LoaderMessage }) {
  const tone = LOADER_TONE[message.tone];
  const Icon = tone === "warn" || tone === "fail" ? CircleAlert : CircleCheck;
  return (
    <span
      data-loader-tone={message.tone}
      className={`inline-flex items-start gap-2 ${TONE[tone].text}`}
    >
      <Icon size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
      <span className="min-w-0 break-words">
        <RichText message={message} />
      </span>
    </span>
  );
}

const SIGNED_OUT_NOTE: LoaderMessage = { tone: "warning", text: SIGNED_OUT, rich: false };

/** One workspace loader: a button that reads the participant's own file and one polite
 * status that announces each result once. The status stays in the accessibility tree while
 * empty, so a result is announced when it appears. The button never becomes `disabled`, so
 * a load never moves keyboard focus; it is `aria-disabled` until the page has hydrated in a
 * deployment that offers the loaders to a signed-in participant, and after a sign-in
 * refusal. `onFile` uses the file with the import's own checks and says what happened. The
 * button is outlined: the Do next bar holds the one filled action. */
export function WorkspaceLoader<K extends WorkspaceFile>({
  lab,
  kind,
  onFile,
  buttonRef,
  blocked = false,
  clearKey,
  className = "mt-3",
  summarized = false,
  autoLoadKey = null,
  runId,
}: {
  lab: WeekId;
  kind: K;
  onFile: (file: WorkspaceBody<K>) => LoaderMessage;
  buttonRef?: RefObject<HTMLButtonElement | null>;
  /** True while the file may not be replaced, such as during a running comparison. */
  blocked?: boolean;
  /** Changes when the participant chooses a file by hand, which retires the last result. */
  clearKey?: number;
  /** The loader's own spacing where it sits. */
  className?: string;
  /** True where the page states a finished load itself: its note is then only announced. */
  summarized?: boolean;
  /** Loads once more each time this changes to a new value, as a press would: a card passes
   * the request ID of its command once that command has settled. */
  autoLoadKey?: string | null;
  /** The card this loader's button runs (`data-card-run`), for the Do next bar. */
  runId?: string;
}) {
  const { gate } = RootRoute.useLoaderData();
  const [mounted, setMounted] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const [message, setMessage] = useState<LoaderMessage | null>(null);
  const busy = useRef(false);
  const handler = useRef(onFile);
  handler.current = onFile;
  const id = useId();
  useEffect(() => setMounted(true), []);
  useEffect(() => {
    setSignedOut(false);
  }, [lab]);
  useEffect(() => {
    setMessage(null);
  }, [lab, clearKey]);
  const offered = mounted && gate.workspaceFiles;
  const available = offered && !signedOut && !blocked;
  // The guided task's current card fills its loader, as every current card's action fills.
  const view = useGuidedView(runId ?? "");
  const load = async () => {
    if (!available || busy.current) return;
    busy.current = true;
    // Clear first, so a repeated result is announced again.
    setMessage(null);
    const result = await loadWorkspaceFile(lab, kind);
    let next: LoaderMessage;
    if (result.state === "ok") {
      try {
        next = handler.current(result.value);
      } catch (cause) {
        next = validationMessage(
          cause instanceof Error ? cause.message : "AgentEats could not use that file.",
        );
      }
    } else {
      if (result.state === "signed-out") setSignedOut(true);
      next = failureMessage(kind, lab, result);
    }
    setMessage(next);
    busy.current = false;
  };
  const loadNow = useRef(load);
  loadNow.current = load;
  const lastKey = useRef(autoLoadKey);
  useEffect(() => {
    if (autoLoadKey && autoLoadKey !== lastKey.current) void loadNow.current();
    lastKey.current = autoLoadKey;
  }, [autoLoadKey]);
  return (
    <div data-workspace-loader={kind} className={className}>
      <button
        ref={buttonRef}
        data-card-run={runId}
        type="button"
        aria-disabled={available ? undefined : true}
        aria-describedby={`${id}-status ${id}-hint`}
        onClick={() => void load()}
        className={`${view === "current" && available ? PRIMARY : ACTION} aria-disabled:cursor-not-allowed aria-disabled:opacity-60`}
      >
        <FolderOpen size={16} aria-hidden="true" />
        {LOAD_BUTTON[kind]}
      </button>
      <p id={`${id}-hint`} className="mt-2 text-sm empty:hidden">
        {mounted && !offered ? <LoaderNote message={SIGNED_OUT_NOTE} /> : null}
      </p>
      <div id={`${id}-status`} role="status" className="text-sm">
        {message ? (
          <p className={summarized && message.tone === "done" ? "sr-only" : "mt-2"}>
            <LoaderNote message={message} />
          </p>
        ) : null}
      </div>
    </div>
  );
}
