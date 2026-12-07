/* What the customer chat says about itself where a participant first meets it: the sheet's top
 * line, and the accessible names of the arrival pill and the minimized pill. The chat is a sample
 * conversation with an AI model playing the customer, so none of it reads as a support bot. */

/** The first line in the chat sheet. */
export const CHAT_NOTE =
  "A sample chat with a simulated customer, played by an AI model. It is not a support bot, nothing here is graded, and it changes nothing in your lab. Messages are not stored beyond this page.";

/** The arrival pill's accessible name: what it is before what it asks. */
export function arrivalLabel(name: string): string {
  return `Sample message from ${name}, a simulated customer. Unread. Open the chat.`;
}

/** The minimized pill's accessible name. */
export function minimizedLabel(name: string, unread: boolean): string {
  return `Talk to ${name}, a simulated customer${unread ? ", unread message" : ""}`;
}
