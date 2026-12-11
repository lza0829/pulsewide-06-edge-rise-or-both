import React, { useCallback, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.summary || data.detail || res.statusText);
  return data;
}

// 底栏字链：避开串帧顶栏芯片 / 场序右侧索引 / 纹深左栏 / 热格顶栏步骤
const NAV = [
  ["/", "脉册开场"],
  ["/period", "周期刻度"],
  ["/duty", "占空对照"],
  ["/edges", "高低边沿"],
  ["/dead", "死区空隙"],
  ["/mid", "中途改册"],
  ["/neighbor", "双路旁听"],
  ["/batch", "合装名册"],
  ["/wave", "波形巡检"],
  ["/synth", "综合晒单"],
  ["/suite", "终局并读"],
  ["/guide", "入门导读"],
];

function Panel({ title, data, err, busy, onRefresh, extra, rich = false }) {
  return (
    <section className="panel">
      <div className="panel-tools">
        {onRefresh && (
          <button type="button" disabled={busy} onClick={onRefresh}>
            {busy ? "处理中…" : "刷新"}
          </button>
        )}
        {extra}
      </div>
      {err && <p className="err">{err}</p>}
      {data?.ok === true && <span className="chip ok">本项过关</span>}
      {data?.ok === false && <span className="chip bad">本项未过</span>}
      <h2>{data?.title || title}</h2>
      <p className="summary">{data?.summary || (busy ? "读取中…" : "暂无数据")}</p>
      {!!data?.lines?.length && (
        <ol className="facts">
          {data.lines
            .filter((line) => {
              if (typeof line !== "string") return false;
              const t = line.trim();
              return t && !t.startsWith("{") && !t.startsWith("[");
            })
            .map((line, i) => (
              <li key={i}>{line}</li>
            ))}
        </ol>
      )}
      {rich && data?.scenarios && <ScenarioCards scenarios={data.scenarios} />}
      {rich && data?.pair_swap && <PairSwap pair={data.pair_swap} />}
      {typeof data?.report === "string" && data.report && (
        <pre className="memo">{data.report}</pre>
      )}
      {data?.table?.headers && (
        <table>
          <thead>
            <tr>
              {data.table.headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.table.rows || []).map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

const CALIBER_OPTIONS = [
  ["edge_rise_only", "只计升高", "戳记总数只数 0→1 升高沿，降低沿不计"],
  ["edge_both", "升降都计", "升高与降低各记一记，总数=升高+降低"],
];

function ScenarioCards({ scenarios }) {
  if (!scenarios?.length) return null;
  return (
    <div className="scenario-grid">
      {scenarios.map((s) => (
        <article key={s.id} className={"scenario" + (s.total === 0 ? " zero" : "")}>
          <header>
            <h3>{s.name}</h3>
            <span className="scenario-total">戳记 {s.total}</span>
          </header>
          <p className="scenario-role">{s.role}</p>
          <p className="scenario-cfg">{s.config}</p>
          <div className="glyph" aria-label={s.glyph}>
            {s.glyph.split("").map((ch, i) => (
              <span key={i} className={ch === "H" ? "hi" : "lo"}>{ch === "H" ? "▔" : "▁"}</span>
            ))}
          </div>
          <dl className="scenario-counts">
            <div><dt>升高</dt><dd>{s.rises}</dd></div>
            <div><dt>降低</dt><dd>{s.falls}</dd></div>
            <div><dt>只计升高</dt><dd>{s.counts_by_caliber.edge_rise_only}</dd></div>
            <div><dt>升降都计</dt><dd>{s.counts_by_caliber.edge_both}</dd></div>
          </dl>
        </article>
      ))}
    </div>
  );
}

function PairSwap({ pair }) {
  if (!pair?.remap?.length) return null;
  return (
    <table className="pair-swap">
      <thead>
        <tr>
          <th>翻面样本</th>
          <th>只计升高</th>
          <th>升降都计</th>
          <th>拨到另一侧后</th>
        </tr>
      </thead>
      <tbody>
        {pair.remap.map((r) => (
          <tr key={r.id}>
            <td>{r.name}</td>
            <td>{r.rise_only}</td>
            <td>{r.both}</td>
            <td>{r.swap_target}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function CaliberBar({ data, onFlip, busy }) {
  if (!data?.options?.length) return null;
  return (
    <div className="caliber-bar">
      <span className="caliber-now">当前口径：{data.caliber_label}</span>
      {CALIBER_OPTIONS.map(([id, label, hint]) => (
        <button
          key={id}
          type="button"
          title={hint}
          disabled={busy || data.caliber === id}
          className={data.caliber === id ? "caliber-btn active" : "caliber-btn"}
          onClick={() => onFlip(id)}
        >
          拨到{label}
        </button>
      ))}
    </div>
  );
}

function useUi(path, method = "GET") {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true);
    setErr("");
    try {
      const d = await api(path, method === "POST" ? { method: "POST", body: "{}" } : undefined);
      setData(d);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  }, [path, method]);
  useEffect(() => {
    if (method === "GET") load();
  }, [load, method]);
  return { data, err, busy, load };
}

function Page({ title, path, method = "GET", runLabel }) {
  const { data, err, busy, load } = useUi(path, method);
  return (
    <Panel
      title={title}
      data={data}
      err={err}
      busy={busy}
      onRefresh={method === "GET" ? load : undefined}
      extra={
        method === "POST" ? (
          <button type="button" disabled={busy} onClick={load}>
            {busy ? "处理中…" : runLabel || "跑一次"}
          </button>
        ) : null
      }
    />
  );
}

function EdgesPage() {
  const { data, err, busy, load } = useUi("/api/edges");
  const [flipBusy, setFlipBusy] = useState(false);
  const [flipErr, setFlipErr] = useState("");
  const flip = useCallback(
    async (caliber) => {
      setFlipBusy(true);
      setFlipErr("");
      try {
        await api("/api/edges/caliber", {
          method: "POST",
          body: JSON.stringify({ caliber }),
        });
        await load();
      } catch (e) {
        setFlipErr(String(e.message || e));
      } finally {
        setFlipBusy(false);
      }
    },
    [load]
  );
  return (
    <Panel
      title="高低边沿"
      data={data}
      err={err || flipErr}
      busy={busy}
      onRefresh={load}
      rich
      extra={<CaliberBar data={data} onFlip={flip} busy={busy || flipBusy} />}
    />
  );
}

export default function App() {
  return (
    <div className="shell">
      <aside className="brandrail" aria-label="品牌">
        <div className="brandmark">脉宽</div>
        <p>周期 · 占空 · 死区</p>
      </aside>
      <div className="maincol">
        <header className="hero">
          <h1>脉宽</h1>
          <p>把周期刻度、占空高低和死区空隙摊开核对。不是片选移位，也不是起止位成帧。</p>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Page title="脉册开场" path="/api/catalog" />} />
            <Route path="/period" element={<Page title="周期刻度" path="/api/period" />} />
            <Route path="/duty" element={<Page title="占空对照" path="/api/duty" method="POST" runLabel="跑占空" />} />
            <Route path="/edges" element={<EdgesPage />} />
            <Route path="/dead" element={<Page title="死区空隙" path="/api/dead" method="POST" runLabel="跑死区" />} />
            <Route path="/mid" element={<Page title="中途改册" path="/api/mid" method="POST" runLabel="跑改册" />} />
            <Route path="/neighbor" element={<Page title="双路旁听" path="/api/neighbor" method="POST" runLabel="跑旁听" />} />
            <Route path="/batch" element={<Page title="合装名册" path="/api/batch" method="POST" runLabel="跑合装" />} />
            <Route path="/wave" element={<Page title="波形巡检" path="/api/wave" method="POST" runLabel="跑波形" />} />
            <Route path="/synth" element={<Page title="综合晒单" path="/api/synth" method="POST" runLabel="跑综合" />} />
            <Route path="/suite" element={<Page title="终局并读" path="/api/suite" method="POST" runLabel="跑终局" />} />
            <Route path="/guide" element={<Page title="入门导读" path="/api/guide" />} />
          </Routes>
        </main>
        <nav className="bottomnav">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>
              {label}
            </NavLink>
          ))}
        </nav>
      </div>
    </div>
  );
}
