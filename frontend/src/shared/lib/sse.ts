/** Parse a `text/event-stream` response body into JSON events. Malformed blocks are skipped. */
export async function* readSseEvents<T = unknown>(response: Response): AsyncGenerator<T> {
  if (!response.body) throw new Error("Streaming response body is unavailable.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const parseBlock = (block: string): T | null => {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (!data) return null;
    try { return JSON.parse(data) as T; } catch { return null; }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() || "";
    for (const block of blocks) {
      const event = parseBlock(block);
      if (event !== null) yield event;
    }
  }
  buffer += decoder.decode();
  const event = parseBlock(buffer);
  if (event !== null) yield event;
}
