import { createCipheriv, createDecipheriv, createHash, randomBytes, randomUUID } from "node:crypto";
import { mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";

export type OAuthSession = {
  sub: string;
  accessToken: string;
  accessExpiresAt: number;
  refreshToken: string;
  expiresAt: number;
};
const SESSION_ID = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const MAX_STORED_BYTES = 32_768;

/** Single-host app sessions survive restarts; OAuth credentials never enter a cookie. */
export class CognitoTokenStore {
  private readonly directory: string;
  private readonly key: Buffer;
  private readonly context: Buffer;
  constructor(
    secret: string,
    issuer: string,
    clientId: string,
    directory = process.env.AGENTEATS_SESSION_DIR || ".local/cognito-sessions",
  ) {
    this.directory = resolve(directory);
    this.key = createHash("sha256").update("agenteats-oauth-session-v1\0").update(secret).digest();
    this.context = Buffer.from(`${issuer}\0${clientId}`);
  }
  private path(id: string) {
    if (!SESSION_ID.test(id)) throw new Error("Invalid OAuth session identity");
    return join(this.directory, `${id}.enc`);
  }
  async put(id: string, session: OAuthSession): Promise<void> {
    const target = this.path(id);
    await mkdir(this.directory, { recursive: true, mode: 0o700 });
    const nonce = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", this.key, nonce);
    cipher.setAAD(Buffer.concat([this.context, Buffer.from(id)]));
    const body = Buffer.concat([cipher.update(JSON.stringify(session), "utf8"), cipher.final()]);
    const encrypted = Buffer.concat([nonce, cipher.getAuthTag(), body]);
    if (encrypted.length > MAX_STORED_BYTES) throw new Error("OAuth session exceeds storage limit");
    const temporary = `${target}.${randomUUID()}.tmp`;
    try {
      await writeFile(temporary, encrypted, { mode: 0o600, flag: "wx" });
      await rename(temporary, target);
    } finally {
      await unlink(temporary).catch(() => {});
    }
  }
  async get(id: string, sub: string, nowSeconds: number): Promise<OAuthSession | null> {
    if (!SESSION_ID.test(id)) return null;
    try {
      const encrypted = await readFile(this.path(id));
      if (encrypted.length < 29 || encrypted.length > MAX_STORED_BYTES) return null;
      const decipher = createDecipheriv("aes-256-gcm", this.key, encrypted.subarray(0, 12));
      decipher.setAuthTag(encrypted.subarray(12, 28));
      decipher.setAAD(Buffer.concat([this.context, Buffer.from(id)]));
      const session = JSON.parse(
        Buffer.concat([decipher.update(encrypted.subarray(28)), decipher.final()]).toString("utf8"),
      );
      if (
        session.sub !== sub ||
        typeof session.accessToken !== "string" ||
        typeof session.refreshToken !== "string" ||
        !Number.isFinite(session.accessExpiresAt) ||
        !Number.isFinite(session.expiresAt)
      )
        return null;
      if (session.expiresAt <= nowSeconds) {
        await this.remove(id);
        return null;
      }
      return session;
    } catch {
      return null;
    }
  }
  async remove(id: string): Promise<void> {
    if (!SESSION_ID.test(id)) return;
    await unlink(this.path(id)).catch((error: NodeJS.ErrnoException) => {
      if (error.code !== "ENOENT") throw error;
    });
  }
}
