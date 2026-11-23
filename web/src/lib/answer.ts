export type Source = { number: number; title: string; url: string | null };

export type AnswerEvent =
  | { event: "sources"; data: Source[] }
  | { event: "token"; data: { text: string } }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };

/** Splits complete Server-Sent Events off the buffer and returns the unfinished rest. */
export function takeEvents(buffer: string): { events: AnswerEvent[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events = blocks.flatMap((block) => {
    const name = block.match(/^event: (.*)$/m)?.[1];
    const data = block.match(/^data: (.*)$/m)?.[1];
    return name && data ? [{ event: name, data: JSON.parse(data) } as AnswerEvent] : [];
  });
  return { events, rest };
}

/**
 * Streams an answer. Read with fetch rather than EventSource, which can't see the status or
 * error body of a failed request. The session cookie goes along on its own.
 */
export async function streamAnswer(
  question: string,
  onEvent: (event: AnswerEvent) => void,
  signal: AbortSignal,
): Promise<number> {
  const response = await fetch(`/api/answer?q=${encodeURIComponent(question)}`, { signal });
  if (!response.ok || !response.body) {
    const detail = await response.json().catch(() => null);
    onEvent({ event: "error", data: { message: detail?.detail ?? `Request failed (${response.status})` } });
    return response.status;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return response.status;
    const { events, rest } = takeEvents(buffer + value);
    buffer = rest;
    events.forEach(onEvent);
  }
}
