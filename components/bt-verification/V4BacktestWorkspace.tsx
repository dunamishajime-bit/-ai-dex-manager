"use client";

import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { Archive, CandlestickChart, Download, History, Play, Pause, RotateCcw } from "lucide-react";
import { BTWorkspaceShell, type BTWorkspaceTab } from "./BTWorkspaceShell";
import { V4ChartGrid, type GridMode } from "./V4ChartGrid";
import { EquityTimelineChart } from "./EquityTimelineChart";
import { addV4Run, listV4Runs, packV4Zip, v4Download, v4ExportFiles, v4FolderPicker, writeV4RunDirectory, V4_FILE_LIMIT,
  removeV4SavedRun, listV4RunDirectories, removeV4RunDirectory, type V4RunDirectory, type StoredV4Run } from "@/lib/bt-verification/v4-storage";
import { createSyntheticV4Run, HOUR, parseV4Run, resolveV4Window, v4JournalAt, v4Label, v4Summary, mixedV4Regimes, V4_NATIVE_MODEL,
  type V4Filter, type V4Months, type V4Params, type V4Run, type V4Scenario } from "@/lib/bt-verification/v4-workspace";

const panel = "min-w-0 rounded-xl border border-sky-900/75 bg-[#0e2034] p-4 sm:p-5";
const input = "min-w-0 rounded-lg border border-[#38566d] bg-[#081728] px-3 py-2 text-sm text-sky-50 focus-visible:outline-2 focus-visible:outline-sky-300";
const btn = "inline-flex items-center justify-center gap-2 rounded-lg border border-sky-600/70 bg-[#153c58] px-3 py-2 text-sm font-semibold text-sky-100 hover:bg-sky-700/35 disabled:opacity-45";
const outcomes = { win: "勝ち", loss: "負け", draw: "引き分け", pending: "決済前", skipped: "見送り", all: "すべて" };
const formats = { synthetic: "模擬相場", historical: "過去の市場データ" };
const regimeNames = { range: "レンジ", trend: "上昇", down: "下落", volatile: "高ボラティリティ" };
const jpy = new Intl.NumberFormat("ja-JP", { style: "currency", currency: "JPY", maximumFractionDigits: 2 });
const initial = (): V4Params => ({ endDate: new Date(Date.now() - 86_400_000).toISOString().slice(0, 10), months: 3,
  scenario: "range", seed: 123456, initialJpy: 10000, feeBps: 10, slippageBps: 0 });

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid min-w-0 gap-1.5 text-xs font-semibold text-slate-300">{label}{children}</label>;
}

function timeline(run: V4Run) {
  const points = new Set([run.startAt, run.endAt, ...run.equity.map(point => point.at)]);
  for (let at = run.startAt; at < run.endAt; at += HOUR) points.add(at);
  for (const t of run.trades) {
    points.add(t.firedAt);
    if (t.filledAt !== null) points.add(t.filledAt);
    if (t.exitAt !== null) points.add(t.exitAt);
  }
  return [...points].sort((a, b) => a - b);
}

export function V4BacktestWorkspace({ openLegacy }: { openLegacy: () => void }) {
  const [tab, setTab] = useState<BTWorkspaceTab>("config");
  const [params, setParams] = useState<V4Params>(initial);
  const [source, setSource] = useState<V4Run["source"]>("historical");
  const [currentSha, setCurrentSha] = useState<string | null>(null);
  const [run, setRun] = useState<V4Run | null>(null);
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [symbol, setSymbol] = useState<string | null>(null);
  const [grid, setGrid] = useState<GridMode>("fit");
  const [filter, setFilter] = useState<V4Filter>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [folder, setFolder] = useState("V4 検証");
  const [library, setLibrary] = useState<StoredV4Run[]>([]);
  const [notice, setNotice] = useState("");
  const [canPickFolder, setCanPickFolder] = useState(false);
  const [deviceRoot, setDeviceRoot] = useState<FileSystemDirectoryHandle | null>(null);
  const [deviceRuns, setDeviceRuns] = useState<V4RunDirectory[]>([]);
  const [deleting, setDeleting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const task = useRef<AbortController | null>(null);
  const [running, setRunning] = useState(false);
  useEffect(() => () => task.current?.abort(), []);
  const points = useMemo(() => run ? timeline(run) : [], [run]);
  const at = points[cursor] ?? 0;
  const last = Math.max(0, points.length - 1);
  const journal = useMemo(() => run ? v4JournalAt(run, at, symbol, filter) : [], [run, at, symbol, filter]);
  const fullJournal = useMemo(() => run ? v4JournalAt(run, run.endAt, null, "all") : [], [run]);
  const summary = useMemo(() => run ? v4Summary(run, run.endAt) : null, [run]);
  const equity = useMemo(() => run?.equity.map(point => ({
    timestamp: new Date(point.at).toISOString(), equity: point.value, btc: null, realized: 0, positions: [], events: [],
  })) ?? [], [run]);
  const missing = useMemo(() => run ? run.symbols.reduce((count, pair) =>
    count + (run.endAt - run.startAt) / HOUR - (run.candles[pair]?.length ?? 0), 0) : 0, [run]);
  const analysis = useMemo(() => {
    const byRule = new Map<string, { pair: string; reason: string; count: number; losses: number; pnl: number }>();
    for (const trade of fullJournal) {
      if (trade.netJpy === null) continue;
      const key = trade.symbol + "\n" + trade.reason;
      const stat = byRule.get(key) ?? { pair: trade.symbol, reason: trade.reason, count: 0, losses: 0, pnl: 0 };
      stat.count += 1;
      stat.losses += trade.outcome === "loss" ? 1 : 0;
      stat.pnl += trade.netJpy;
      byRule.set(key, stat);
    }
    return [...byRule.values()].sort((a, b) => b.losses - a.losses || a.pair.localeCompare(b.pair));
  }, [fullJournal]);
  const folderRuns = useMemo(() => library.filter(item => item.folder === folder.trim()), [library, folder]);
  const savedFolders = [...new Set(library.map(item => item.folder))];

  useEffect(() => {
    if (!playing || tab !== "playback") return;
    const timer = window.setInterval(() => setCursor(i => Math.min(last, i + speed)), 160);
    return () => window.clearInterval(timer);
  }, [last, playing, speed, tab]);
  useEffect(() => { if (cursor >= last) setPlaying(false); }, [cursor, last]);
  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/system/operation-summary", { cache: "no-store", signal: controller.signal })
      .then(async response => response.ok ? response.json() : null).then(data => {
        const current = data?.orderAvailability?.runners?.find((row: { name?: string; process?: string }) => row.name === "V4" && row.process === "RUNNING");
        if (typeof current?.sourceSha === "string" && /^[a-f0-9]{40}$/.test(current.sourceSha)) setCurrentSha(current.sourceSha);
      }).catch(() => undefined);
    void listV4Runs().then(setLibrary).catch(() => undefined);
    setCanPickFolder(v4FolderPicker() !== null);
    return () => controller.abort();
  }, []);

  let period: ReturnType<typeof resolveV4Window> | undefined;
  try { period = resolveV4Window(params.endDate, params.months); } catch { /* invalid editor state */ }

  function load(runValue: V4Run) {
    setRun(runValue);
    setPlaying(false);
    setCursor(Math.min(31, timeline(runValue).length - 1));
    setSymbol(null);
    setSelected(null);
    setSource(runValue.source);
    setParams({ endDate: runValue.endDate, months: runValue.months, seed: runValue.seed, scenario: runValue.scenario,
      initialJpy: runValue.initialJpy, feeBps: runValue.feeBps, slippageBps: runValue.slippageBps });
    setTab("playback");
  }

  async function startBacktest(event: FormEvent) {
    event.preventDefault();
    if (task.current) return;
    const controller = new AbortController();
    task.current = controller;
    const signal = controller.signal;
    setRunning(true);
    setNotice("本番V4の稼働版を照合しています。");
    try {
      const submit = await fetch("/api/bt-verification/v4", {method: "POST", signal,
        headers: {"Content-Type": "application/json"}, body: JSON.stringify({source, params})});
      const requested = await submit.json();
      if (!submit.ok || typeof requested.id !== "string") throw Error(requested.error ?? "BTを開始できませんでした。");
      while (!signal.aborted) {
        await new Promise<void>(resolve => window.setTimeout(resolve, 1700));
        if (signal.aborted) break;
        const response = await fetch("/api/bt-verification/v4?id=" + encodeURIComponent(requested.id), {signal,cache:"no-store"});
        const result = await response.json();
        if (!response.ok || result.status === "failed") throw Error(result.error ?? "BTを実行できませんでした。");
        if (result.status === "complete") {
          load(parseV4Run(result.run));
          setNotice("V4のバックテストが完了しました。");
          break;
        }
        if (result.progress) {
          const {stage,done,total}=result.progress;
          setNotice(stage === "market" ? `確定市場データを準備中 ${done} / ${total} 通貨` : `V4を時系列で実行中 ${done} / ${total} 時間`);
        }
      }
    } catch (error) {
      if (!signal.aborted) setNotice(error instanceof Error ? error.message : "BTを実行できませんでした。");
    } finally {
      task.current = null;
      if (!signal.aborted) setRunning(false);
    }
  }
  async function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    try {
      if (file.size > V4_FILE_LIMIT) throw new Error("32MB以下のV4実行JSONを選んでください。");
      const loaded = parseV4Run(JSON.parse(await file.text()));
      load(loaded);
      setNotice(loaded.source === "historical" ? "保存された版・期間の過去BTを読み込みました。" : "模擬の実行結果を読み込みました。");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "ファイルを読み込めませんでした。");
    }
  }

  async function save() {
    if (!run) return;
    try {
      const name = folder.trim();
      if (!name || name.length > 80) throw new Error("研究フォルダ名は1〜80文字で入力してください。");
      await addV4Run({ folder: name, run, id: run.id });
      setLibrary(await listV4Runs());
      setNotice("実行結果を「" + name + "」に保存しました。");
    } catch (error) {
      setNotice(error instanceof Error && error.name === "ConstraintError" ? "この実行IDは保存済みです。新しい実行は別IDになります。" :
        error instanceof Error ? error.message : "端末内に保存できませんでした。");
    }
  }

  function downloadZip() {
    try {
      const bytes = packV4Zip(v4ExportFiles(folder.trim(), folderRuns.map(item => item.run)));
      v4Download("DisDex-V4-backtests.zip", bytes.buffer, "application/zip");
      setNotice(folderRuns.length + "件の実行を ZIP にまとめました。");
    } catch (error) { setNotice(error instanceof Error ? error.message : "ZIPを作成できませんでした。"); }
  }

  async function saveToDevice() {
    const pick = v4FolderPicker();
    if (!pick || !run) return;
    try {
      const directory = await pick({ mode: "readwrite" });
      await writeV4RunDirectory(directory, folder.trim(), run);
      setNotice("選択したフォルダの V4 配下に保存しました。");
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      setNotice(error instanceof Error ? error.message : "選択したフォルダに保存できませんでした。");
    }
  }


  async function deleteSaved(item: StoredV4Run) {
    if (deleting || !window.confirm("ブラウザの「" + item.folder + "」から、このレポート1件を削除しますか？\n" +
      item.run.endDate + "・" + item.run.months + "か月・" + item.id.slice(0,8))) return;
    setDeleting(true);
    try {
      await removeV4SavedRun(item.id, item.folder);
      setLibrary(old => old.filter(row => row.id !== item.id));
      setNotice("ブラウザの保存レポートを1件削除しました。端末に書き出したファイルは残っています。");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "保存レポートを削除できませんでした。");
    } finally { setDeleting(false); }
  }

  async function chooseDeviceReports() {
    const pick = v4FolderPicker();
    if (!pick || deleting) return;
    try {
      const root = await pick({ mode: "readwrite" });
      const rows = await listV4RunDirectories(root);
      setDeviceRoot(root);
      setDeviceRuns(rows);
      setNotice(rows.length ? "選んだ端末フォルダの V4 レポートを表示しています。" :
        "このフォルダの V4 配下に保存レポートはありません。保存時に選んだ親フォルダを指定してください。");
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) setNotice("端末フォルダのレポートを読み出せませんでした。");
    }
  }

  async function deleteDevice(item: V4RunDirectory) {
    if (!deviceRoot || deleting || !window.confirm("端末のフォルダから、このレポート1件を削除しますか？\n" +
      item.name + "\nこの操作は元に戻せません。")) return;
    setDeleting(true);
    try {
      await removeV4RunDirectory(deviceRoot, item.name);
      setDeviceRuns(old => old.filter(row => row.name !== item.name));
      setNotice("端末の保存レポートを1件削除しました。ブラウザ内の保存データは変更していません。");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "端末のレポートを削除できませんでした。");
    } finally { setDeleting(false); }
  }

  const onTabChange = (next: BTWorkspaceTab) => {
    setTab(next);
    setNotice("");
    if (next !== "playback") setPlaying(false);
  };

  return <BTWorkspaceShell activeTab={tab} onTabChange={onTabChange} sourceStatus={run ? formats[run.source] : "V4 バックテスト"}>
    <div className="mb-3 flex flex-wrap justify-between gap-3 text-xs text-slate-300">
      <span>{run?.engine === V4_NATIVE_MODEL ? "本番V4の判定コードで実行した記録・モデル約定" : run ? "保存されたBT記録の再生" : "V4単体のバックテスト"}</span>
      <button className="inline-flex items-center gap-1.5 text-sky-300 hover:underline" type="button" onClick={openLegacy}><History size={14} /> 従来のBT再生</button>
    </div>
    <input ref={fileInput} type="file" accept=".json,application/json" aria-label="V4実行JSONを選択" className="sr-only" onChange={importFile} />
    {notice && <p role="status" className="mb-3 rounded-lg bg-sky-950/75 px-3 py-2 text-sm text-sky-100">{notice}</p>}
    {tab === "config" && <section className={panel}>
      <h2 className="text-xl font-bold text-white">V4 バックテスト条件</h2>
      <form onSubmit={startBacktest} className="mt-4 grid gap-4">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="ロジック"><select className={input}><option>V4</option></select></Field>
          <Field label="データ"><select className={input} value={source} onChange={e => setSource(e.target.value as V4Run["source"])}>
            <option value="synthetic">模擬相場</option><option value="historical">Asterの過去市場データ</option>
          </select></Field>
          <Field label="期間"><select className={input} value={params.months} onChange={e => setParams({ ...params, months: Number(e.target.value) as V4Months })}>
            {[3, 6, 12].map(n => <option key={n} value={n}>{n}か月</option>)}
          </select></Field>
          <Field label="終了日を含む（UTC）"><input className={input} type="date" required value={params.endDate} onChange={e => setParams({ ...params, endDate: e.target.value })} /></Field>
        </div>
        <p className="text-sm text-sky-200">
          {period ? v4Label(period.startAt) + " 〜 " + v4Label(period.endAt) + "（終端除外）" : "有効な終了日を入力してください。"}
        </p>
        <div className="rounded-lg border border-sky-900 bg-sky-950/40 p-3 text-xs leading-6 text-slate-300">
          現行V4 Runner SHA <span className="break-all font-mono text-sky-200">{currentSha ?? "照合待ち"}</span><br />
          {source === "synthetic" ? "14通貨の模擬足を生成し、照合済みの本番V4判定コードに渡します。" :
            "Aster先物の確定足を取得し、照合済みの本番V4判定コードで新規実行します。必要な足が欠けている場合は停止します。"}
          <br />約定は足を使ったモデルです。V4単体、1 USDT = 150円、最小注文5 USDTで計算し、過去市場データでは公開Fundingを使います。他Runnerとの競合、実板や部分約定は含みません。
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {source === "synthetic" && <Field label="相場"><select className={input} value={params.scenario} onChange={e => setParams({ ...params, scenario: e.target.value as V4Scenario })}>
            <option value="range">レンジ</option><option value="trend">上昇</option><option value="down">下落</option><option value="volatile">高ボラティリティ</option><option value="mixed">混合（レンジ・上昇・下落・高ボラ）</option>
          </select></Field>}
          {([["seed", "乱数シード", 1, 4294967295, 1], ["initialJpy", "初期資金（円）", 1, 1e12, 1],
            ["feeBps", "手数料（片道bps）", 0, 999, .1], ["slippageBps", "スリッページ（片道bps）", 0, 999, .1]] as const)
            .filter(([key]) => key !== "seed" || source === "synthetic").map(([key, name, min, max, step]) => <Field label={name} key={key}>
              <input className={input} type="number" required min={min} max={max} step={step} value={params[key]}
                onChange={e => setParams({ ...params, [key]: Number(e.target.value) })} />
            </Field>)}
        </div>
        {source === "synthetic" && params.scenario === "mixed" && period &&
          <ul className="grid gap-1 text-xs text-slate-300 sm:grid-cols-2 lg:grid-cols-4">
            {mixedV4Regimes(period.startAt,period.endAt).map(phase => <li key={phase.scenario}>
              {regimeNames[phase.scenario]} · {v4Label(phase.startAt).slice(0, 16)} UTC から
            </li>)}
          </ul>}
        <div className="flex flex-wrap gap-2.5">
          <button type="submit" className={btn} disabled={!period || running}><Play size={16} />
            {source === "synthetic" ? "模擬検証を実行" : "過去市場データで実行"}
          </button>
          <button type="button" className={btn} onClick={() => fileInput.current?.click()}><Archive size={16} /> BT実行JSONを読み込む</button>
          {run && <button type="button" className={btn} onClick={() => setTab("playback")}>直前の再生を開く</button>}
        </div>
      </form>
    </section>}

    {tab === "playback" && run && <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-bold text-white"><CandlestickChart size={20} className="text-sky-300" /> 対象{run.symbols.length}通貨のチャート</h2>
        {!symbol && <label className="hidden items-center gap-2 text-xs text-slate-300 lg:flex">PCの表示
          <select value={grid} className={input} onChange={e => setGrid(e.target.value as GridMode)}>
            <option value="fit">全通貨を1画面</option><option value="three">3列・ゆったり</option><option value="four">4列・コンパクト</option>
          </select>
        </label>}
      </div>
      <div className="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(225px,22%)]">
        <V4ChartGrid run={run} at={at} symbol={symbol} onSymbol={setSymbol} mode={grid} />
        <aside className="flex min-w-0 flex-col rounded-xl border border-sky-900/75 bg-[#0d1e32] p-3 xl:max-h-[min(62dvh,635px)]" aria-label="判定の記録">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-bold text-white">{symbol ? symbol + " の判定" : "判定の記録"}</h3>
            <select aria-label="判定で絞り込む" className={input} value={filter} onChange={e => setFilter(e.target.value as V4Filter)}>
              <option value="all">すべて</option><option value="loss">負けのみ</option><option value="win">勝ちのみ</option>
              <option value="draw">引き分け</option><option value="pending">決済前</option>
            </select>
          </div>
          <p className="my-2 text-xs text-slate-400">{symbol ?? "全通貨"} · 再生時点まで {journal.length}件</p>
          <div className="max-h-96 flex-1 space-y-2 overflow-y-auto xl:max-h-none">
            {!journal.length && <p className="py-2 text-sm text-slate-400">この時点に該当する記録はありません。</p>}
            {journal.slice(0, 150).map(t => <button type="button" key={t.id} aria-current={selected === t.id ? "true" : undefined}
              onClick={() => { setPlaying(false); setCursor(points.indexOf(t.firedAt)); setSymbol(t.symbol); setSelected(t.id); }}
              className="block w-full rounded-lg border border-[#28465d] bg-[#102941] px-2.5 py-2 text-left text-xs leading-5 text-slate-200 hover:border-sky-400 focus-visible:outline-2 focus-visible:outline-sky-300">
              <span className="flex flex-wrap justify-between gap-1"><strong className="text-sky-100">{t.symbol} · {t.side}</strong>
                <strong className={t.outcome === "loss" ? "text-rose-300" : t.outcome === "win" ? "text-emerald-300" : "text-slate-300"}>
                  {outcomes[t.outcome]} {t.netJpy !== null && jpy.format(t.netJpy)}
                </strong></span>
              <span className="block">{v4Label(t.firedAt)} {t.outcome === "skipped" ? "見送り" : "発火"} · {t.reason}</span>
              {t.exitAt !== null && <span className="block text-slate-400">{v4Label(t.exitAt)} 決済 · {t.exitReason}</span>}
            </button>)}
          </div>
          {journal.length > 150 && <p className="mt-1 text-xs text-slate-400">最新150件を表示。全明細はCSVに含めます。</p>}
        </aside>
      </div>
      <div className="my-3 rounded-xl border border-sky-900/75 bg-[#0a1d32] p-3">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={btn} onClick={() => { if (cursor >= last) setCursor(0); setPlaying(p => !p); }}>
            {playing ? <Pause size={14} /> : <Play size={14} />}{playing ? "一時停止" : "再生"}
          </button>
          <button type="button" className={btn} aria-label="先頭に戻す" onClick={() => {setPlaying(false); setCursor(0);}}><RotateCcw size={15} /></button>
          <label className="flex items-center gap-1.5 text-xs text-slate-300">速度<select className={input} value={speed} onChange={e => setSpeed(Number(e.target.value))}>
            <option value={1}>1×</option><option value={5}>5×</option><option value={20}>20×</option>
          </select></label>
          <span className="ml-auto text-xs font-mono text-sky-100">{v4Label(at)}</span>
        </div>
        <input type="range" aria-label="全通貨の再生位置" min={0} max={last} value={cursor}
          className="mt-3 w-full accent-sky-400" onChange={e => { setPlaying(false); setCursor(Number(e.target.value)); }} />
      </div>
      <details className={panel}><summary className="cursor-pointer text-sm font-bold text-white">再生時点の資金推移</summary>
        <EquityTimelineChart frames={equity} cursor={Math.max(0, run.equity.findLastIndex(p => p.at <= at))} />
      </details>
    </>}

    {(tab === "playback" || tab === "results" || tab === "report") && !run && <p className={panel}>条件設定から模擬検証を実行するか、過去BTの実行JSONを読み込んでください。</p>}
    {tab === "results" && run && summary && <section className={panel}>
      <h2 className="text-xl font-bold text-white">期間全体の検証結果</h2>
      <p className="mt-2 break-all text-xs text-slate-400">{formats[run.source]} · {run.version} · {v4Label(run.startAt)} 〜 {v4Label(run.endAt)}</p>
      <dl className="my-4 grid grid-cols-2 gap-2 xl:grid-cols-4">
        {([["最終観測資産", summary.latest === null ? "未取得" : jpy.format(summary.latest)], ["費用込み決済損益", jpy.format(summary.net)],
          ["最大DD", summary.maxDd.toFixed(2) + "%"], ["決済済み", summary.closed + "件"],
          ["勝ち／負け／引分", summary.wins + "／" + summary.losses + "／" + summary.draws],
          ["決済済みの手数料", jpy.format(summary.fees)], ["欠損の確定足", missing + "本"], ["共有本番条件", "未再現"]] as const)
          .map(([label, value]) => <div key={label} className="rounded-lg bg-[#0a192d] p-3"><dt className="text-xs text-slate-400">{label}</dt>
            <dd className="mt-1 font-semibold text-sky-100">{value}</dd></div>)}
      </dl>
      <EquityTimelineChart frames={equity} cursor={equity.length - 1} />
    </section>}

    {tab === "report" && run && <section className={panel}>
      <h2 className="text-xl font-bold text-white">通貨 × 発火条件の集計</h2>
      <p className="my-2 text-sm text-slate-400">決済済みを集計し、重複期間や同じシードの実行は別の標本として足さずに比較してください。</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{["通貨", "発火条件", "決済件数", "負け", "負け率", "費用込み損益"].map(label => <th key={label} className="px-2 py-2 text-sky-100">{label}</th>)}</tr></thead>
        <tbody>{analysis.map(stat => <tr key={stat.pair + stat.reason} className="border-t border-slate-700/50">
          {[stat.pair, stat.reason, stat.count, stat.losses, (100 * stat.losses / stat.count).toFixed(2) + "%", jpy.format(stat.pnl)]
            .map((cell, i) => <td key={i} className="px-2 py-2 text-slate-300">{cell}</td>)}</tr>)}</tbody>
      </table></div>
      {!analysis.length && <p className="py-2 text-sm text-slate-400">集計できる決済がありません。</p>}
      <div className="mt-4 flex flex-wrap gap-2">{(["summary.csv", "trades.csv"] as const).map(file =>
        <button type="button" key={file} className={btn}
          onClick={() => v4Download(file, v4ExportFiles(folder, [run])[file], "text/csv;charset=utf-8")}><Download size={15} /> {file} を保存</button>)}</div>
    </section>}

    {tab === "library" && <section className={panel}>
      <h2 className="text-xl font-bold text-white">保存データ</h2>
      <p className="my-2 text-sm text-slate-400">研究フォルダはこの端末のブラウザに保存します。別の端末で使う場合はZIPを保存してください。</p>
      <div className="mt-4 flex flex-wrap items-end gap-2.5">
        <Field label="研究フォルダ">
          <input className={input} value={folder} maxLength={80} list="v4-bt-folders" onChange={e => setFolder(e.target.value)} />
          <datalist id="v4-bt-folders">{savedFolders.map(name => <option value={name} key={name} />)}</datalist>
        </Field>
        <button type="button" className={btn} disabled={!run} onClick={save}>現在の結果をフォルダに保存</button>
        {canPickFolder && <button type="button" className={btn} disabled={!run} onClick={saveToDevice}>端末のフォルダを選んで保存</button>}
        <button type="button" className={btn} onClick={() => fileInput.current?.click()}>実行JSONを読み込む</button>
        <button type="button" className={btn} disabled={!run} onClick={() => run && v4Download("run.json", JSON.stringify(run), "application/json")}>実行JSONを保存</button>
        <button type="button" className={btn} disabled={!folderRuns.length} onClick={downloadZip}><Download size={15} /> {folderRuns.length}件を一括ZIPで保存</button>
      </div>
      <div className="mt-4 grid gap-2">{folderRuns.map(({ run: saved, folder: savedFolder }) => <div key={saved.id}
        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#28435a] bg-[#0a1b2c] px-3 py-2 text-sm text-sky-100">
        <span>{formats[saved.source]} · {saved.months}か月 · {saved.endDate} · {saved.id.slice(0, 8)}</span>
        <button type="button" className={btn} onClick={() => load(saved)}>結果を再生</button>
        <button type="button" className={btn + " border-red-700 text-red-200"} disabled={deleting}
          onClick={() => deleteSaved({ id: saved.id, folder: savedFolder, run: saved })}>保存データを削除</button>
        {saved.source === "synthetic" && saved.engine !== V4_NATIVE_MODEL && <button type="button" className={btn} onClick={() => {
          const { endDate, months, seed, scenario, initialJpy, feeBps, slippageBps } = saved;
          load(createSyntheticV4Run({ endDate, months, seed, scenario, initialJpy, feeBps, slippageBps }, crypto.randomUUID()));
        }}>以前の模擬ルールで再実行</button>}
        {saved.engine === V4_NATIVE_MODEL && <button type="button" className={btn} onClick={() => { load(saved); setTab("config"); }}>実行条件を使う</button>}
      </div>)}
      {!folderRuns.length && <p className="text-sm text-slate-400">このフォルダに保存された実行はありません。</p>}
      {canPickFolder && <div className="mt-5 rounded-lg border border-slate-700 p-3">
        <h3 className="mb-2 text-sm font-semibold text-white">端末に保存したレポート</h3>
        <button type="button" className={btn} disabled={deleting} onClick={chooseDeviceReports}>保存先の親フォルダを選ぶ</button>
        {deviceRoot && <div className="mt-3 grid gap-2">
          <p className="text-xs text-slate-400">{deviceRoot.name} / V4</p>
          {deviceRuns.map(item => <div key={item.name} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span>{item.source} · {item.months}か月 · {item.date} · {item.id.slice(0,8)}</span>
            <button type="button" className={btn + " border-red-700 text-red-200"} disabled={deleting}
              onClick={() => deleteDevice(item)}>端末から削除</button>
          </div>)}
          {!deviceRuns.length && <p className="text-xs text-slate-400">保存レポートはありません。</p>}
        </div>}
      </div>}
</div>
    </section>}
  </BTWorkspaceShell>;
}
