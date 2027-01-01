// Sends the requests of docs/window/api.md.

/** A request that was refused, or got no reply at all. The message is for the student. */
export class RequestError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

/** Return the text of the reply, or throw a RequestError. */
async function request(path, options) {
  let response;
  let text;
  try {
    response = await fetch(path, options);
    text = await response.text();
  } catch {
    throw new RequestError(
      "no_reply",
      "Study Coach does not answer. Close the window and open it again. Your answers are saved.",
    );
  }
  if (response.ok) return text;
  const { error } = JSON.parse(text);
  throw new RequestError(error.code, error.message);
}

/** Send a request and return the reply. Without a body it is a GET, otherwise a POST. */
export async function send(path, body) {
  const options = {};
  if (body !== undefined) {
    options.method = "POST";
    // Only the content of a file is sent as it is.
    options.body = body instanceof ArrayBuffer ? body : JSON.stringify(body);
  }
  return JSON.parse(await request(path, options));
}

export function loadSampleNotes() {
  return request("sample.md");
}

let lastRequest = Promise.resolve();

/**
 * Like send(), but it waits until the requests before it are done. Every request that changes
 * something, or returns what is saved, goes this way. So the last click is also the last one that
 * is saved, and an older reply never comes after a newer one.
 */
export function sendInOrder(path, body) {
  const reply = lastRequest.then(() => send(path, body));
  lastRequest = reply.catch(() => {}); // the next request is sent also after an error
  return reply;
}
