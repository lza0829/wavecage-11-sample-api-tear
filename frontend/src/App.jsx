import React, { useCallback, useEffect, useMemo, useState } from "react";

async function api(path, opts) {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!r.ok) {
    const t = await r.text();
    throw new Error(t || r.statusText);
  }
  return r.json();
}

function Lamp({ ok, label }) {
  const cls = ok == null ? "lamp" : ok ? "lamp ok" : "lamp bad";
  const text = ok == null ? "未跑" : ok ? "过" : "红";
  return (
    <span className={cls}>
      <i />
      {label ? `${label}·${text}` : text}
    </span>
  );
}

function Meter({ title, value, ok, ratio }) {
  const cls = ["meter", ok == null ? "idle" : ok ? "ok" : "bad"].join(" ");
  const width = Math.max(0, Math.min(100, (ratio ?? (ok ? 1 : 0.15)) * 100));
  return (
    <div className={cls} data-gate={title}>
      <div className="lab-row">
        <span>{title}</span>
        <Lamp ok={ok} />
      </div>
      <div className="val">{value ?? "—"}</div>
      <div className="bar">
        <i style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}

function wavePath(samples) {
  if (!samples?.length) return "";
  let max = 1e-9;
  for (const s of samples) max = Math.max(max, Math.abs(s.位移 || 0));
  const w = 640;
  const h = 140;
  const mid = h / 2;
  return samples
    .map((s, i) => {
      const x = (i / Math.max(1, samples.length - 1)) * w;
      const y = mid - ((s.位移 || 0) / max) * (h * 0.42);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export default function App() {
  const [status, setStatus] = useState(null);
  const [catalog, setCatalog] = useState({ 工况: [], 演练: [] });
  const [caseId, setCaseId] = useState("sine_safe");
  const [drillId, setDrillId] = useState("drill_stable");
  const [last, setLast] = useState(null);
  const [gates, setGates] = useState(null);
  const [exportText, setExportText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [drillResult, setDrillResult] = useState(null);

  const solve = last?.最近求解;
  const asan = last?.最近安检;
  const samples = solve?.位移抽样 || [];
  const path = useMemo(() => wavePath(samples), [samples]);

  // Round identity pins the five surfaces (cells / API table / gates / summary /
  // counters) to one 轮次. A selected case that differs from the pinned round is
  // an explicit stale-context state, never silently presented as the new outline.
  // Round identity pins the five surfaces (cells / API table / gates / summary /
  // counters) to one 轮次.
  const roundId = solve?.轮次 || null;
  const roundTs = solve?.采样时刻 || null;

  const currentCase = useMemo(
    () => (catalog.工况 || []).find((c) => c.编号 === caseId),
    [catalog, caseId],
  );

  // A selected case that differs from the pinned round is an explicit stale
  // context state, never silently presented as the new waveform outline.
  const contextMismatch =
    !!solve && !!currentCase && solve.工况编号 && solve.工况编号 !== caseId;

  const refresh = useCallback(async () => {
    setErr("");
    const [st, cat, lt, ex] = await Promise.all([
      api("/api/status"),
      api("/api/catalog"),
      api("/api/last"),
      api("/api/export"),
    ]);
    setStatus(st);
    setCatalog(cat);
    setLast(lt);
    setGates(lt.门闩);
    setExportText(ex.文本 || "");
  }, []);

  useEffect(() => {
    refresh().catch((e) => setErr(String(e.message || e)));
  }, [refresh]);

  const runSolve = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api("/api/solve", {
        method: "POST",
        body: JSON.stringify({ 编号: caseId }),
      });
      // Pin the freshly advanced round immediately: the cells and lamps render
      // the exact response round instead of waiting on the aggregate refresh.
      setGates(r.门闩);
      setLast((prev) => ({ ...(prev || {}), 最近求解: r.结果, 门闩: r.门闩 }));
      await refresh();
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const runAsan = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api("/api/asan", {
        method: "POST",
        body: JSON.stringify({ 编号: caseId }),
      });
      setGates(r.门闩);
      setLast((prev) =>
        prev
          ? { ...prev, 最近安检: r.结果, 门闩: r.门闩 }
          : { 最近安检: r.结果, 门闩: r.门闩 },
      );
      await refresh();
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const runDrill = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api("/api/drill", {
        method: "POST",
        body: JSON.stringify({ 编号: drillId }),
      });
      // A side drill reports its own 核对/裁决 in the drill panel only. It has
      // no authority to replace the bench round, the gate column or the summary.
      setDrillResult(r);
      await refresh();
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const g = gates || {};
  const cflRatio = solve?.稳定比 != null ? Math.min(1, Number(solve.稳定比) / 1.2) : 0;
  const driftRatio =
    solve?.能量漂移 != null ? Math.min(1, 1 - Math.min(1, Number(solve.能量漂移) * 8)) : 0;
  const errRatio =
    solve?.最大对照误差 != null
      ? Math.min(1, 1 - Math.min(1, Number(solve.最大对照误差) * 40))
      : 0;

  return (
    <div className="lab">
      <aside className="rail">
        <div className="rail-brand">
          <strong>弦笼</strong>
          <em>波动求解实验台</em>
        </div>

        <h3>弦册</h3>
        <ul className="case-list">
          {(catalog.工况 || []).map((c) => (
            <li key={c.编号}>
              <button
                type="button"
                className={caseId === c.编号 ? "on" : ""}
                onClick={() => setCaseId(c.编号)}
              >
                <span className="t">{c.标题}</span>
                <span className="s">
                  {c.边界} · {c.说明}
                </span>
              </button>
            </li>
          ))}
        </ul>

        <div className="rail-actions">
          <button type="button" className="primary" disabled={busy} onClick={runSolve}>
            推进求解
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={runAsan}>
            净化安检
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={() => refresh()}>
            重读弦况
          </button>
        </div>

        <div className="rail-meta">
          求解 {status?.求解次数 ?? 0} · 安检 {status?.安检次数 ?? 0} · 演练{" "}
          {status?.演练次数 ?? 0}
          <br />
          普通二进制 {status?.普通二进制就绪 ? "就绪" : "缺"} · 净化二进制{" "}
          {status?.净化二进制就绪 ? "就绪" : "缺"}
        </div>
      </aside>

      <main className="bench">
        <div className="bench-head">
          <div>
            <h2>{currentCase?.标题 || "未选工况"}</h2>
            <p>{currentCase?.说明 || "从左侧弦册点选一条弦。"}</p>
          </div>
          <div className="bench-actions">
            <button
              type="button"
              className="ghost"
              disabled={busy}
              onClick={async () => {
                const ex = await api("/api/export");
                setExportText(ex.文本 || "");
              }}
            >
              写出弦况摘要
            </button>
          </div>
        </div>

        {err ? <div className="err">{err}</div> : null}

        <div
          className="string-stage"
          data-round={roundId || ""}
          data-case={solve?.工况编号 || ""}
          data-context-mismatch={contextMismatch ? "true" : "false"}
        >
          <div className="cap">
            <span className="cap-title">
              弦床 · 位移轮廓
              {roundId ? (
                <em className="round-badge" data-round-badge={roundId} data-round-ts={roundTs || ""}>
                  轮次 {roundId}｜{roundTs || "时刻未知"}｜{solve?.工况标题 || ""}（{solve?.工况编号 || ""}）
                </em>
              ) : null}
            </span>
            <span className="cap-count" data-sample-count={samples.length}>
              {solve
                ? `格点抽样 ${samples.length} 点 · 全量渲染 · 与接口位移抽样逐点同值`
                : "尚未推进"}
            </span>
          </div>
          {contextMismatch ? (
            <div className="context-warn" data-context-warn="true" role="alert">
              弦册当前选中「{currentCase?.标题}（{caseId}）」，弦床仍属轮次 {roundId} 的「
              {solve?.工况标题}（{solve?.工况编号}）」旧轮廓。陈旧抽样不得冒充新波形——请点「推进求解」
              为当前弦生成同轮抽样。
            </div>
          ) : null}
          <svg className="wave-svg" viewBox="0 0 640 140" preserveAspectRatio="none">
            <line className="axis" x1="0" y1="70" x2="640" y2="70" />
            {path ? <path d={path} /> : null}
          </svg>
        </div>

        {samples.length ? (
          <div
            className="sample-strip"
            data-round={roundId || ""}
            data-case={solve?.工况编号 || ""}
            data-sample-count={samples.length}
            data-pointwise="exact"
          >
            {samples.map((s) => (
              <div
                className="sample-cell"
                key={s.序号}
                data-序号={s.序号}
                data-位移={s.位移}
                data-round={roundId || ""}
              >
                <span className="cell-idx">#{s.序号}</span>
                <b className="cell-val">{String(s.位移)}</b>
              </div>
            ))}
          </div>
        ) : (
          <div className="note">弦床空闲。选定工况后点「推进求解」，轮廓与抽样会落在这里。</div>
        )}

        <div className="note">{solve?.摘要 || status?.说明 || ""}</div>
      </main>

      <aside className="gates">
        <h3>闸列</h3>
        <Meter
          title="稳定比"
          value={solve?.稳定比 != null ? Number(solve.稳定比).toFixed(4) : null}
          ok={solve ? !!solve.稳定比通过 : null}
          ratio={solve ? (solve.稳定比通过 ? 0.85 : cflRatio) : 0}
        />
        <Meter
          title="能量漂移"
          value={solve?.能量漂移 != null ? Number(solve.能量漂移).toFixed(5) : null}
          ok={solve ? !!solve.能量通过 : null}
          ratio={solve ? (solve.能量通过 ? Math.max(0.35, driftRatio) : 0.2) : 0}
        />
        <Meter
          title="对照误差"
          value={solve?.最大对照误差 != null ? Number(solve.最大对照误差).toFixed(6) : null}
          ok={solve ? !!solve.对照通过 : null}
          ratio={solve ? (solve.对照通过 ? Math.max(0.4, errRatio) : 0.18) : 0}
        />
        <Meter
          title="内存安检"
          value={asan ? (asan.安检净 ? "净" : "红") : null}
          ok={asan ? !!asan.安检净 : null}
          ratio={asan ? (asan.安检净 ? 1 : 0.25) : 0}
        />
        <Meter
          title="求解耗时"
          value={
            solve?.耗时毫秒 != null
              ? `${Number(solve.耗时毫秒).toFixed(1)} ms`
              : null
          }
          ok={g.求解耗时 ? !!g.求解耗时.通过 : solve ? !!solve.耗时通过 : null}
          ratio={solve ? 0.7 : 0}
        />
        <div className="note" style={{ background: "transparent", color: "#93a0b8", borderColor: "#3a7a5c" }}>
          {asan?.安检说明 || "安检未跑。闸列与弦床同轮对照。"}
        </div>
        <div
          className="round-line"
          data-round-line="true"
          data-solve-round={roundId || ""}
          data-asan-round={asan?.轮次 || ""}
          data-same-round={solve && asan && solve.轮次 && asan.轮次 === solve.轮次 ? "true" : "false"}
        >
          同轮对账：求解轮次 {roundId || "—"}
          {asan ? ` ｜ 安检轮次 ${asan.轮次 || "—"}` : " ｜ 安检未跑"}
          {solve && asan && solve.轮次 && asan.轮次 === solve.轮次 ? " ｜ 同轮闭合" : ""}
        </div>
      </aside>

      <footer className="foot">
        <section>
          <h3>演练条</h3>
          <div className="drill-row">
            <select value={drillId} onChange={(e) => setDrillId(e.target.value)}>
              {(catalog.演练 || []).map((d) => (
                <option key={d.编号} value={d.编号}>
                  {d.标题}
                </option>
              ))}
            </select>
            <div className="foot-actions">
              <button type="button" className="primary" disabled={busy} onClick={runDrill}>
                跑演练
              </button>
            </div>
          </div>
          <p className="note" style={{ margin: 0 }}>
            {(catalog.演练 || []).find((d) => d.编号 === drillId)?.说明 || ""}
          </p>
          {drillResult ? (
            <>
              <p className="note" style={{ marginTop: "0.5rem" }}>
                「{drillResult.演练?.标题}」{drillResult.演练通过 ? "通过" : "未过"}
              </p>
              <ul className="checks">
                {(drillResult.核对 || []).map((k) => (
                  <li key={k.项} className={k.通过 ? "ok" : "bad"}>
                    {k.项}:{k.通过 ? "过" : "红"}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
        <section>
          <h3>弦况摘要</h3>
          <pre>{exportText || "摘要空。求解或写出后显示纯文本行。"}</pre>
        </section>
      </footer>
    </div>
  );
}
