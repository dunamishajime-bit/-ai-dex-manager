import { parseV4Run, v4Summary, v4Time, type V4Run } from "./v4-workspace";

export type V4Files = Record<string, string>;
export const V4_FILE_LIMIT = 32 * 1024 * 1024;
const ZIP_LIMIT = 64 * 1024 * 1024;
const text = new TextEncoder();

function csv(rows: (string | number | null)[][]) {
  return rows.map(row => row.map(value => {
    const normalized = typeof value === "string" && /^[\s]*[=+@-]/.test(value) ? "'" + value : (value ?? "");
    return '"' + String(normalized).replace(/"/g, '""') + '"';
  }).join(",")).join("\r\n") + "\r\n";
}

export function v4ExportFiles(folder: string, inputs: V4Run[]): V4Files {
  const runs = inputs.map(parseV4Run);
  if (!runs.length || runs.length > 100 || new Set(runs.map(r => r.id)).size !== runs.length) {
    throw new Error("実行IDの重複、または一括出力件数の上限を確認してください。");
  }
  const path = (run: V4Run) => "runs/" + run.id + "/run.json";
  return {
    "manifest.json": JSON.stringify({ schema: "disdex-v4-bt-archive/v1", folder, currency: "JPY", timezone: "UTC",
      runs: runs.map(r => ({ id: r.id, path: path(r), source: r.source, version: r.version, configDigest: r.configDigest,
        dataRef: r.dataRef, engine: r.engine, seed: r.seed, months: r.months, startAt: v4Time(r.startAt), endAt: v4Time(r.endAt) })) }, null, 2),
    "summary.csv": csv([["run_id", "logic", "source", "version", "start_utc", "end_exclusive_utc", "initial_jpy",
      "fee_bps", "slippage_bps", "closed", "wins", "losses", "draws", "net_pnl_jpy", "fees_jpy", "max_dd_pct",
      "missing_h1", "shared_account_parity"],
    ...runs.map(r => {
      const s = v4Summary(r, r.endAt);
      const missing = r.symbols.reduce((sum, symbol) => sum + (r.endAt - r.startAt) / 3_600_000 - (r.candles[symbol]?.length ?? 0), 0);
      return [r.id, "V4", r.source, r.version, v4Time(r.startAt), v4Time(r.endAt), r.initialJpy, r.feeBps, r.slippageBps,
        s.closed, s.wins, s.losses, s.draws, s.net, s.fees, s.maxDd, missing, "UNVERIFIED"];
    })]),
    "trades.csv": csv([["run_id", "event_id", "symbol", "side", "fired_at_utc", "filled_at_utc", "exit_at_utc", "decision",
      "entry_reason", "exit_reason", "fees_jpy", "net_pnl_jpy"],
    ...runs.flatMap(r => r.trades.map(t => [r.id, t.id, t.symbol, t.side, v4Time(t.firedAt),
      t.filledAt === null ? null : v4Time(t.filledAt), t.exitAt === null ? null : v4Time(t.exitAt),
      t.filledAt === null ? "SKIPPED" : t.exitAt === null ? "PENDING" : "CLOSED", t.reason, t.exitReason, t.feeJpy, t.netJpy]))]),
    ...Object.fromEntries(runs.map(r => [path(r), JSON.stringify(r)])),
  };
}

const crcTable = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let i = 0; i < 8; i++) n = (n >>> 1) ^ (n & 1 ? 0xedb88320 : 0);
  return n >>> 0;
});

export function packV4Zip(files: V4Files) {
  const entries = Object.entries(files).map(([name, source]) => {
    const data = text.encode(source);
    let crc = 0xffffffff;
    for (const b of data) crc = (crc >>> 8) ^ crcTable[(crc ^ b) & 0xff];
    return { name: text.encode(name), data, crc: (crc ^ 0xffffffff) >>> 0 };
  });
  const localBytes = entries.reduce((n, e) => n + 30 + e.name.length + e.data.length, 0);
  const directoryBytes = entries.reduce((n, e) => n + 46 + e.name.length, 0);
  if (entries.length > 65535 || localBytes + directoryBytes + 22 > ZIP_LIMIT) throw new Error("ZIPが64MBを超えます。対象実行を減らしてください。");
  const output = new Uint8Array(localBytes + directoryBytes + 22), view = new DataView(output.buffer);
  const word = (at: number, n: number) => view.setUint16(at, n, true);
  const long = (at: number, n: number) => view.setUint32(at, n, true);
  let local = 0, directory = localBytes;
  for (const e of entries) {
    long(local, 0x04034b50); word(local + 4, 20); word(local + 6, 0x800); word(local + 12, 33);
    long(local + 14, e.crc); long(local + 18, e.data.length); long(local + 22, e.data.length); word(local + 26, e.name.length);
    output.set(e.name, local + 30); output.set(e.data, local + 30 + e.name.length);
    long(directory, 0x02014b50); word(directory + 4, 20); word(directory + 6, 20); word(directory + 8, 0x800);
    word(directory + 14, 33); long(directory + 16, e.crc); long(directory + 20, e.data.length);
    long(directory + 24, e.data.length); word(directory + 28, e.name.length); long(directory + 42, local);
    output.set(e.name, directory + 46);
    local += 30 + e.name.length + e.data.length;
    directory += 46 + e.name.length;
  }
  long(directory, 0x06054b50); word(directory + 8, entries.length); word(directory + 10, entries.length);
  long(directory + 12, directoryBytes); long(directory + 16, localBytes);
  return output;
}

export type StoredV4Run = { id: string; folder: string; run: V4Run };

function openV4Library() {
  return new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open("disdex-v4-backtest", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("runs", { keyPath: "id" });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export async function addV4Run(item: StoredV4Run) {
  const db = await openV4Library();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("runs", "readwrite");
      tx.objectStore("runs").add(item);
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error);
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}

export async function listV4Runs(): Promise<StoredV4Run[]> {
  const db = await openV4Library();
  try {
    return await new Promise((resolve, reject) => {
      const req = db.transaction("runs").objectStore("runs").getAll();
      req.onsuccess = () => resolve(req.result as StoredV4Run[]);
      req.onerror = () => reject(req.error);
    });
  } finally { db.close(); }
}

export function v4FolderPicker() {
  const host = window as Window & { showDirectoryPicker?: (options: { mode: "readwrite" }) => Promise<FileSystemDirectoryHandle> };
  return typeof host.showDirectoryPicker === "function" ? host.showDirectoryPicker.bind(host) : null;
}

export async function writeV4RunDirectory(root: FileSystemDirectoryHandle, folder: string, run: V4Run) {
  const files = v4ExportFiles(folder, [run]);
  const strategy = await root.getDirectoryHandle("V4", { create: true });
  const release = run.endDate + "_" + (run.source === "historical" ? "過去" : "模擬") + "_" + run.months + "か月_" + run.id;
  try {
    await strategy.getDirectoryHandle(release);
    throw new Error("この実行のフォルダは保存済みです。");
  } catch (error) {
    if (!(error instanceof DOMException && error.name === "NotFoundError")) throw error;
  }
  const directory = await strategy.getDirectoryHandle(release, { create: true });
  for (const [name, bytes] of [["summary.csv", files["summary.csv"]], ["trades.csv", files["trades.csv"]],
    ["run.json", files["runs/" + run.id + "/run.json"]]]) {
    const file = await directory.getFileHandle(name, { create: true });
    const stream = await file.createWritable();
    try { await stream.write(bytes); await stream.close(); }
    catch (error) { await stream.abort().catch(() => undefined); throw error; }
  }
}

export function v4Download(name: string, body: BlobPart, type: string) {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const node = document.createElement("a");
  node.href = url;
  node.download = name;
  node.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
