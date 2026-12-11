#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wavecage-11「同轮五处吻合」验收脚本（甲乙双路 + 四演练规定顺序 + 两工况前后闭合）。

它做什么
--------
1. 健康/目录检查：10 个工况、6 个演练，且规定的四个演练 id 齐全。
2. 验收甲路（Path A，sine_safe）：POST /api/solve（= 页面「推进求解」）开场 →
   核对接口位移表/位移抽样 → 用 jsdom 探针渲染**真实前端 App** 逐点比对弦床抽样 →
   核对闸列 DOM 与门闩 → 核对 /api/export 弦况摘要同轮逐点 → 按规定顺序跑四个演练
   （drill_compare → drill_asan_clean → drill_stable → drill_energy），
   并验证演练后页面钉住的仍是甲路轮次（演练无权改写抽样结论）。
3. 验收乙路（Path B，sine_safe）：先用 jsdom 读弦床抽样开场 → 再推进求解 →
   接口 → 闸列 → 摘要 → POST /api/asan 净化安检（同轮绑定、净态、耗时合规）。
4. fine_mesh 细网格弦：推进 → 接口/摘要/DOM 逐点 → 切换上下文警示检查 → 净化安检。
5. 班次计数台账：每次动作前后取 /api/status，断言求解/安检/演练按语义精确递增。
6. 产出 runs/<时间戳>/ 原始 JSON + verdict.json，并在 archives/ 下写两份前后闭合
   对账记录（对账记录-sine_safe.md / 对账记录-fine_mesh.md）。
7. --ui-campaign：额外运行 acceptance/dom_probe/driver.cjs campaign，驱动真实按钮
   走完甲路/乙路/四演练/邻工况切换，生成绿态 UI 凭证原始捕获。

用法
----
  python3 acceptance/run_acceptance.py                 # HTTP+DOM 验收
  python3 acceptance/run_acceptance.py --ui-campaign  # 另跑真实 UI 全旅程探针
  BASE_URL=http://127.0.0.1:13040 python3 acceptance/run_acceptance.py --skip-dom

退出码 0 = 全部硬性核对通过；非 0 = 有未完成项。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARCH = ROOT / "archives"
RUNS_ROOT = ARCH / "runs"
DOM_DIR = ROOT / "acceptance" / "dom_probe"
WAVE_LAB_NODE_MODULES = Path("/home/node/wave-lab/domprobe/node_modules")

BASE = os.environ.get("WAVECAGE_API", "http://127.0.0.1:13040").rstrip("/")
SOLVE_MS_LIMIT = 15000.0
ASAN_MS_LIMIT = 30000.0

# Independent numerics gates mirrored from cpp/src/casebook.cpp (not trusting
# only the server's own verdict).
CASE_SPEC: dict[str, dict[str, Any]] = {
    "sine_safe": {"标题": "正弦安全弦", "格点": 82, "抽样": 28, "步长": 3,
                  "cfl上限": 1.0, "误差上限": 3e-3, "能量上限": 5e-2},
    "fine_mesh": {"标题": "细网格弦", "格点": 162, "抽样": 27, "步长": 6,
                  "cfl上限": 1.0, "误差上限": 2e-3, "能量上限": 4e-2},
}
DRILL_ORDER = ["drill_compare", "drill_asan_clean", "drill_stable", "drill_energy"]
DRILL_TITLES = {
    "drill_compare": "对照合取",
    "drill_asan_clean": "安检净跑",
    "drill_stable": "稳定比收口",
    "drill_energy": "能量漂移门",
}
TZ8 = timezone(timedelta(hours=8))


# --------------------------------------------------------------------------- #
# Small HTTP client (stdlib only)
# --------------------------------------------------------------------------- #
class Http:
    def __init__(self, base: str):
        self.base = base

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 120.0):
        url = self.base + path
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                ms = (time.perf_counter() - t0) * 1000
                return resp.status, json.loads(raw), ms, None
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            ms = (time.perf_counter() - t0) * 1000
            return e.code, None, ms, raw[:1000]
        except Exception as e:  # noqa: BLE001
            ms = (time.perf_counter() - t0) * 1000
            return 0, None, ms, f"{type(e).__name__}: {e}"


# --------------------------------------------------------------------------- #
# Check ledger
# --------------------------------------------------------------------------- #
class Ledger:
    def __init__(self):
        self.checks: list[dict[str, Any]] = []

    def check(self, route: str, name: str, ok: bool, **detail: Any) -> bool:
        row = {"route": route, "name": name, "ok": bool(ok), "detail": detail}
        self.checks.append(row)
        flag = "PASS" if ok else "FAIL"
        print(f"  [{flag}] {route} :: {name}" + (f" — {detail.get('info', '')}" if detail.get("info") else ""))
        return bool(ok)

    @property
    def all_ok(self) -> bool:
        return all(c["ok"] for c in self.checks)


def now_local_iso() -> str:
    return datetime.now(TZ8).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# DOM probe bridge
# --------------------------------------------------------------------------- #
def run_dom_scenario(scenario: str, out_path: Path, skip_dom: bool, log: list[str],
                      base_url: str = BASE) -> dict[str, Any] | None:
    if skip_dom:
        return None
    node = shutil.which("node") or "node"
    driver = DOM_DIR / "driver.cjs"
    if not driver.exists():
        raise FileNotFoundError(f"DOM driver missing: {driver}")
    env = os.environ.copy()
    np_paths = [str(DOM_DIR / "node_modules"), str(WAVE_LAB_NODE_MODULES)]
    if env.get("NODE_PATH"):
        np_paths.append(env["NODE_PATH"])
    env["NODE_PATH"] = ":".join(np_paths)
    env["PROBE_BUNDLE"] = str(DOM_DIR / "app-bundle.cjs")
    env["WAVECAGE_API"] = base_url
    out_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [node, str(driver), scenario, str(out_path)],
        cwd=str(DOM_DIR), env=env, capture_output=True, text=True, timeout=600,
    )
    dt = (time.perf_counter() - t0) * 1000
    log.append(f"node {scenario} rc={proc.returncode} {dt:.0f}ms out={out_path}")
    if proc.stdout.strip():
        log.append(proc.stdout.strip()[-500:])
    if proc.returncode != 0 and not out_path.exists():
        log.append("STDERR: " + proc.stderr[-2000:])
        return {"ok": False, "error": f"driver rc={proc.returncode}: {proc.stderr[-1000:]}"}
    data = json.loads(out_path.read_text(encoding="utf-8"))
    data["_runner_rc"] = proc.returncode
    return data


def meter_maps(page: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """The App's Meter renders the verdict LAMP text (过/红/未跑) in .lamp and
    the metric/state VALUE in .val; for 内存安检 a clean run shows lamp=过 and
    value=净."""
    meters = page.get("闸列") or []
    return (
        {m["标题"]: m["灯"] for m in meters},
        {m["标题"]: m["值"] for m in meters},
        {m["标题"]: m.get("类") or "" for m in meters},
    )


def dom_pointwise_checks(led: Ledger, route: str, probe: dict, expect_round: str, expect_case: str,
                         expect_n: int, run_dir: Path, tag: str) -> dict:
    """Assert a `read` probe's rendered cells are exactly the API round."""
    audit = probe.get("audit") or {}
    page = probe.get("page") or {}
    ok = True
    ok &= led.check(route, f"DOM逐点文本精确一致({tag})",
                    audit.get("文本精确一致数") == expect_n and audit.get("dom格数") == expect_n,
                    期望点数=expect_n, dom格数=audit.get("dom格数"),
                    文本精确=audit.get("文本精确一致数"), data精确=audit.get("data精确一致数"),
                    缺失=audit.get("dom缺失序号"))
    ok &= led.check(route, f"DOM data-位移逐点钩子精确({tag})",
                    audit.get("data精确一致数") == expect_n,
                    data精确=audit.get("data精确一致数"))
    stage = page.get("弦床阶段") or {}
    ok &= led.check(route, f"DOM轮次钉住({tag})", stage.get("round") == expect_round,
                    期望轮次=expect_round, 实际=stage.get("round"))
    ok &= led.check(route, f"DOM工况钉住({tag})", stage.get("case") == expect_case,
                    期望工况=expect_case, 实际=stage.get("case"))
    badge = page.get("轮次徽标") or {}
    ok &= led.check(route, f"DOM轮次徽标可见({tag})", badge.get("轮次") == expect_round,
                    徽标=badge)
    return {"ok": ok, "audit": audit, "page": page}


# --------------------------------------------------------------------------- #
# Per-round API verification
# --------------------------------------------------------------------------- #
def verify_solve_round(led: Ledger, http: Http, route: str, resp: dict, case_id: str) -> dict:
    """Verify one /api/solve response: identity, full table, samples, gates."""
    spec = CASE_SPEC[case_id]
    r = resp["结果"]
    gates = resp.get("门闩") or {}
    round_id = r.get("轮次")
    ts = r.get("采样时刻")
    led.check(route, "轮次号单调身份存在", bool(re.fullmatch(r"R\d{4}", str(round_id))), 轮次=round_id)
    led.check(route, "采样时刻ISO存在", bool(ts) and "T" in str(ts), 采样时刻=ts)
    led.check(route, "工况编号正确", r.get("工况编号") == case_id, 实际=r.get("工况编号"))
    table = r.get("位移表") or []
    samples = r.get("位移抽样") or []
    led.check(route, "接口全位移表点数", len(table) == spec["格点"], 点数=len(table), 期望=spec["格点"])
    led.check(route, "接口抽样点数/步长", len(samples) == spec["抽样"] and r.get("抽样步长") == spec["步长"],
              抽样数=len(samples), 步长=r.get("抽样步长"), 期望抽样=spec["抽样"], 期望步长=spec["步长"])
    # Re-derive the backend sampling contract from the full table.
    step = max(1, len(table) // 24)
    expected_samples = [{"序号": i, "位移": round(table[i], 8)} for i in range(0, len(table), step)]
    led.check(route, "抽样是全表的确定性等步长子集", samples == expected_samples,
              步长=step, 抽样数=len(samples))
    # Independent numeric thresholds.
    led.check(route, "稳定比数值在门内", float(r.get("稳定比") or 0) <= spec["cfl上限"] + 1e-12,
              稳定比=r.get("稳定比"), 上限=spec["cfl上限"], 服务判定=r.get("稳定比通过"))
    led.check(route, "能量漂移数值在门内", float(r.get("能量漂移") or 1e9) <= spec["能量上限"],
              能量漂移=r.get("能量漂移"), 上限=spec["能量上限"], 服务判定=r.get("能量通过"))
    led.check(route, "对照误差数值在门内", float(r.get("最大对照误差") or 1e9) <= spec["误差上限"],
              最大对照误差=r.get("最大对照误差"), 上限=spec["误差上限"], 服务判定=r.get("对照通过"))
    # Server gate aggregation agrees.
    for key, field in [("稳定比", "稳定比通过"), ("能量漂移", "能量通过"), ("对照误差", "对照通过")]:
        led.check(route, f"门闩[{key}]通过", bool((gates.get(key) or {}).get("通过")) and bool(r.get(field)),
                  门闩=(gates.get(key) or {}).get("通过"), 结果字段=r.get(field))
    led.check(route, "门闩[求解耗时]合规", bool((gates.get("求解耗时") or {}).get("通过")),
              后端测量毫秒=(gates.get("求解耗时") or {}).get("实际毫秒"), 上限=SOLVE_MS_LIMIT)
    led.check(route, "进程异常门为0", bool((gates.get("进程异常") or {}).get("通过")),
              实际=(gates.get("进程异常") or {}).get("实际"))
    led.check(route, "求解子进程耗时合规", float(r.get("耗时毫秒") or 0) <= SOLVE_MS_LIMIT,
              耗时毫秒=r.get("耗时毫秒"))
    return {"round": round_id, "ts": ts, "result": r, "gates": gates}


def verify_export(led: Ledger, route: str, export: dict, round_id: str, case_id: str, samples: list) -> None:
    text = export.get("文本") or ""
    led.check(route, "摘要携带本轮轮次", export.get("轮次") == round_id and round_id in text,
              export轮次=export.get("轮次"))
    led.check(route, "摘要携带采样时刻", str(export.get("采样时刻") or "") in text, 时刻=export.get("采样时刻"))
    led.check(route, "摘要携带工况标题", CASE_SPEC[case_id]["标题"] in text)
    tokens = {int(i): float(v) for i, v in re.findall(r"#(-?\d+)=([-0-9.eE+]+)", text)}
    mismatches = []
    for s in samples:
        i = int(s["序号"])
        if i not in tokens or abs(tokens[i] - float(s["位移"])) > 1e-12:
            mismatches.append((i, s["位移"], tokens.get(i)))
    led.check(route, "摘要逐点引用本轮全部抽样", len(tokens) >= len(samples) and not mismatches,
              摘要点数=len(tokens), 抽样点数=len(samples), 不一致=mismatches[:5])


def status_counts(http: Http) -> dict:
    st, j, ms, err = http.call("GET", "/api/status")
    if st != 200:
        raise RuntimeError(f"/api/status failed {st} {err}")
    return {k: int(j[k]) for k in ("求解次数", "安检次数", "演练次数")}


# --------------------------------------------------------------------------- #
# Markdown reconciliation records
# --------------------------------------------------------------------------- #
def point_table_md(rows: list[dict]) -> str:
    out = ["| 序号 | API 位移 | DOM 读数 | DOM data 精确 |", "|---:|---:|---:|:---:|"]
    for r in rows:
        out.append(f"| {r['序号']} | {r['api位移']} | `{r.get('dom文本')}` | "
                   f"{'是' if r.get('data精确') else '否'} |")
    return "\n".join(out)


def write_records(rec: dict, verdict: dict, red_audit: dict | None) -> None:
    ARCH.mkdir(parents=True, exist_ok=True)
    for case_id, title in [("sine_safe", "正弦安全弦"), ("fine_mesh", "细网格弦")]:
        rounds = rec["cases"][case_id]
        green = rounds.get("green_round") or {
            "round": "（本轮未取得）", "ts": "—", "result": {}, "gates": {},
        }
        dom_audit = rounds.get("dom_audit") or {}
        rows = (dom_audit.get("逐点") or [])
        red_section = ""
        if red_audit:
            if case_id == "sine_safe":
                rr = red_audit["R1_推进求解_sine"]
                red_section = f"""
### 红态基线（T_red，2026-12-11 08:48–09:01 +08，原始未修复栈）

- 原始 App 仅渲染前 **{rr['DOM抽样格数']}/{rr['API位移抽样点数']}** 个抽样格且 `toFixed(4)` 降精度；全精度文本一致 **{rr['可见格全精度精确一致数']}**、data 逐点钩子 **{rr['data逐点钩子数']}**；16 个接口点（含波峰邻近 #36–#81）未上屏。
- R3 中 `drill_energy`（fine_mesh）经真实演练条触发后覆盖全局最近轮，页面选中仍为「正弦安全弦」而摘要已改写为「细网格弦」（见 `../红态凭证-RED.md` 第 3 节）。
- 红态原始证据：`red/red-capture-original-app.json`、`red/red-audit-corrected.json`。
"""
            else:
                rr = red_audit["R2_接口已新_抽样仍旧"]
                red_section = f"""
### 红态基线（T_red，2026-12-11 08:48–09:01 +08，原始未修复栈）

- 选切「细网格弦」后标题已变、弦床仍是 sine_safe 旧 12 格；后端直接推进 fine_mesh 新拍（{rr['API新轮抽样数']} 点）后，陈旧格对**旧正弦轮**四位吻合 **{rr['陈旧格仍匹配R1正弦四位舍入数']}/12**，对**新细网格 API 轮**仅 **{rr['陈旧格匹配R2细网格API数']}/12**（边界 #0 巧合）。
- `drill_energy` 演练把全局 last/摘要串成 fine_mesh 轮。
- 红态原始证据：`red/red-capture-original-app.json`（R2/R3 段）、`red/red-audit-corrected.json`。
"""
        gates = green["gates"]
        asan = rounds.get("asan") or {}
        asan_gate = (gates.get("内存安检") or {})
        md = f"""# 前后闭合对账记录 —— {title}（`{case_id}`）

- 任务：wavecage-11-sample-api-tear
- 生成时间：{now_local_iso()}（UTC+8）
- 验收脚本：`acceptance/run_acceptance.py`；原始机读证据：`runs/{rec['run_name']}/`
- 红态凭证：[`../红态凭证-RED.md`](../红态凭证-RED.md)（T_red 早于本记录全部绿态轮次）
- 绿态凭证：[`../绿态凭证-GREEN.md`](../绿态凭证-GREEN.md)（T_green）

## 一、红→绿闭合结论

{red_section}
**修复后同轮核对（本记录绿态轮 {green['round']}，采样时刻 {green['ts']}）：**

- 接口全位移表 **{len(green['result'].get('位移表') or [])} 点**；位移抽样 **{len(green['result'].get('位移抽样') or [])} 点**，与全表等步长子集严格一致；
- 真实 jsdom App 渲染抽样格 **{dom_audit.get('dom格数')}** 个，文本全精度一致 **{dom_audit.get('文本精确一致数')}/{dom_audit.get('api抽样数')}**，`data-序号/data-位移` 逐点一致 **{dom_audit.get('data精确一致数')}/{dom_audit.get('api抽样数')}**；
- 闸列：稳定比 `{green['result'].get('稳定比')}`（{('过' if green['result'].get('稳定比通过') else '红')}，门 ≤{CASE_SPEC[case_id]['cfl上限']}）、
  能量漂移 `{green['result'].get('能量漂移')}`（{('过' if green['result'].get('能量通过') else '红')}，门 ≤{CASE_SPEC[case_id]['能量上限']}）、
  最大对照误差 `{green['result'].get('最大对照误差')}`（{('过' if green['result'].get('对照通过') else '红')}，门 ≤{CASE_SPEC[case_id]['误差上限']}）、
  求解耗时 `{green['result'].get('耗时毫秒')} ms`（门 {SOLVE_MS_LIMIT:g} ms）；
- 净化安检：**{asan.get('安检净') and '净态' or ('红/未跑')}**（`{asan.get('安检说明', '—')}`，耗时 `{asan.get('耗时毫秒')}` ms，门 {ASAN_MS_LIMIT:g} ms，绑定轮次 `{asan.get('轮次')}`）；
- 摘要 `/api/export` 携带同一轮次 `{green['round']}`、同一采样时刻并逐点引用全部抽样；班次计数台账见 `verdict.json`。
- 本记录全部硬性核对：**{'全部通过' if verdict['all_ok'] else '存在失败，见 verdict.json'}**。

## 二、绿态逐点对账表（DOM 读数 ↔ 接口位移抽样，同轮 `{green['round']}`）

{point_table_md(rows) if rows else '（DOM 探针未运行：--skip-dom）'}

## 三、班次计数前后台账（本次脚本运行，相对基线增量）

| 动作 | 求解次数增量 | 安检次数增量 | 演练次数增量 |
|---|---:|---:|---:|
"""
        for row in rec["counter_ledger"]:
            md += (f"| {row['动作']} | +{row['求解次数']} | +{row['安检次数']} "
                   f"| +{row['演练次数']} |\n")
        md += f"""
## 四、演练条顺序核对（规定顺序：对照合取 → 安检净跑 → 稳定比收口 → 能量漂移门）

| 顺序 | 演练 | 工况 | 演练通过 | 核对项 | 关键证据 |
|---:|---|---|:---:|---|---|
"""
        for i, d in enumerate(rec["drills"], 1):
            checks = "；".join(f"{k}:{'过' if ok else '红'}" for k, ok in d["核对"])
            extra = ""
            if d["编号"] == "drill_asan_clean":
                a = d.get("安检") or {}
                extra = f"ASan 净={a.get('安检净')}，{a.get('安检说明')}，{a.get('耗时毫秒')}ms"
            if d["编号"] == "drill_energy":
                s = d.get("求解") or {}
                extra = f"fine_mesh 能量漂移={s.get('能量漂移')}（通过={s.get('能量通过')}）"
            md += f"| {i} | {d['标题']} `{d['编号']}` | {d['工况']} | {'是' if d['演练通过'] else '否'} | {checks} | {extra} |\n"
        md += f"""
## 五、复跑方式

```bash
# 1) 启动后端（标准部署用 docker compose；本机验收用 acceptance 同环境的 uvicorn）
cd /workspace/backend && python3 -m uvicorn app.main:app --host 127.0.0.1 --port 13040
# 2) 前端构建（可选；DOM 探针直接打包 src/App.jsx）
cd /workspace/frontend && npm run build
# 3) 安装 DOM 探针依赖并打包真实 App
cd /workspace/acceptance/dom_probe && npm install && ./bundle.sh
# 4) 运行验收
python3 /workspace/acceptance/run_acceptance.py --ui-campaign
```
"""
        out = ARCH / f"对账记录-{case_id}.md"
        out.write_text(md, encoding="utf-8")
        print("WROTE", out)


# --------------------------------------------------------------------------- #
# Main campaign
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=BASE)
    ap.add_argument("--out", default=None)
    ap.add_argument("--skip-dom", action="store_true")
    ap.add_argument("--ui-campaign", action="store_true",
                    help="run the full real-button jsdom campaign probe and archive it")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")

    run_name = "accept-" + datetime.now(TZ8).strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.out) if args.out else RUNS_ROOT / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "dom").mkdir(exist_ok=True)

    led = Ledger()
    http = Http(base)
    log: list[str] = []
    campaign: dict[str, Any] = {"run_name": run_name, "base": base, "startedAt": now_local_iso()}
    rec: dict[str, Any] = {"run_name": run_name,
                           "cases": {"sine_safe": {}, "fine_mesh": {}},
                           "drills": [], "counter_ledger": []}

    # ---- 0. health / catalog / fixed-code sanity ------------------------- #
    st, health, ms, err = http.call("GET", "/api/health")
    if st != 200 or not health or health.get("状态") != "正常":
        print(f"后端不可用：{BASE} /api/health -> {st} {err}")
        return 2
    print(f"[boot] backend healthy at {BASE} ({ms:.0f} ms)")

    st, cat, _, err = http.call("GET", "/api/catalog")
    if st != 200:
        print(f"/api/catalog failed: {err}")
        return 2
    case_ids = {c["编号"] for c in cat["工况"]}
    drill_ids = [d["编号"] for d in cat["演练"]]
    led.check("目录", "10 个工况", len(cat["工况"]) == 10, 数量=len(cat["工况"]))
    for cid in CASE_SPEC:
        led.check("目录", f"工况存在 {cid}", cid in case_ids)
    for did in DRILL_ORDER:
        led.check("目录", f"规定演练存在 {did}（{DRILL_TITLES[did]}）", did in drill_ids)

    c0 = status_counts(http)
    print(f"[counts] baseline {c0}")
    rec["baseline_counts"] = c0

    def count_delta(action: str, before: dict, after: dict, expect: dict) -> None:
        d = {k: after[k] - before[k] for k in before}
        row = {"动作": action, **d}
        rec["counter_ledger"].append(row)
        for k, v in expect.items():
            led.check("班次计数", f"{action} :: {k} +{v}", d[k] == v, 增量=d[k], 期望=v)

    # ---- 1. 验收甲路：sine_safe 推进求解开场 ----------------------------- #
    print("\n=== 验收甲路 Path A：推进求解 sine_safe ===")
    before = status_counts(http)
    t0 = time.perf_counter()
    st, A, http_ms, err = http.call("POST", "/api/solve", {"编号": "sine_safe"})
    if st != 200:
        print(f"Path A solve failed {st} {err}")
        return 2
    print(f"[A] POST /api/solve sine_safe http={http_ms:.0f}ms")
    led.check("甲路", "POST /api/solve 200 且为修复版（含轮次/全表）",
               "轮次" in A["结果"] and "位移表" in A["结果"], 顶层键=sorted(A["结果"].keys())[:8])
    A_info = verify_solve_round(led, http, "甲路", A, "sine_safe")
    after = status_counts(http)
    count_delta("甲路-推进求解(sine)", before, after, {"求解次数": 1, "安检次数": 0, "演练次数": 0})

    # A3 DOM bed read (same round)
    dom_A = run_dom_scenario("read", run_dir / "dom" / "read-A-sine.json", args.skip_dom, log, base)
    if dom_A is not None:
        dom_A_res = dom_pointwise_checks(led, "甲路", dom_A, A_info["round"], "sine_safe",
                                         CASE_SPEC["sine_safe"]["抽样"], run_dir, "甲路正弦")
        # Gate lamps in the real DOM for the four solve gates must read 过.
        lamps = {m["标题"]: m["灯"] for m in (dom_A["page"].get("闸列") or [])}
        for title in ("稳定比", "能量漂移", "对照误差", "求解耗时"):
            led.check("甲路", f"DOM闸列灯[{title}]为过", lamps.get(title) == "过", 灯=lamps.get(title))
        rec["cases"].setdefault("sine_safe", {})["dom_audit_A"] = dom_A_res["audit"]

    # A5 summary
    st, exA, _, _ = http.call("GET", "/api/export")
    verify_export(led, "甲路", exA, A_info["round"], "sine_safe", A["结果"]["位移抽样"])

    # A6 drills in mandated order
    print("\n=== 演练条规定顺序：compare -> asan_clean -> stable -> energy ===")
    pinned_round_after_A = A_info["round"]
    for idx, did in enumerate(DRILL_ORDER, 1):
        title = DRILL_TITLES[did]
        before_d = status_counts(http)
        st, dr, dms, err = http.call("POST", "/api/drill", {"编号": did}, timeout=180)
        if st != 200:
            led.check("演练", f"{idx}.{did} HTTP200", False, error=err)
            continue
        dcat = next(d for d in cat["演练"] if d["编号"] == did)
        checks_ok = all(c["通过"] for c in dr.get("核对", [])) if dr.get("核对") else bool(dr.get("演练通过"))
        led.check("演练顺序", f"{idx}. {did} {title} 演练通过", bool(dr.get("演练通过")) and checks_ok,
                  核对=dr.get("核对"), http毫秒=round(dms))
        if did == "drill_asan_clean":
            a = dr.get("安检") or {}
            led.check("演练顺序", "drill_asan_clean 真净化净态", a.get("安检净") is True,
                      安检净=a.get("安检净"), 说明=a.get("安检说明"), 耗时毫秒=a.get("耗时毫秒"))
            led.check("演练顺序", "ASan 耗时合规", float(a.get("耗时毫秒") or 0) <= ASAN_MS_LIMIT,
                      耗时毫秒=a.get("耗时毫秒"))
        if did == "drill_energy":
            s = dr.get("求解") or {}
            led.check("演练顺序", "drill_energy 为 fine_mesh 且能量门过",
                      s.get("工况编号") == "fine_mesh" and s.get("能量通过") is True,
                      能量漂移=s.get("能量漂移"))
        after_d = status_counts(http)
        expect_d = {"求解次数": 1, "安检次数": 1 if dcat.get("要安检") else 0, "演练次数": 1}
        count_delta(f"演练{idx}-{title}", before_d, after_d, expect_d)
        rec["drills"].append({
            "顺序": idx, "编号": did, "标题": title, "工况": dcat["工况"],
            "演练通过": dr.get("演练通过"), "核对": [(c["项"], c["通过"]) for c in dr.get("核对", [])],
            "求解": dr.get("求解"), "安检": dr.get("安检"),
        })

    # Drill isolation: the page's pinned bench round must still be Path A R.
    st, last_after_drills, _, _ = http.call("GET", "/api/last")
    pinned = last_after_drills.get("最近求解") or {}
    led.check("演练隔离", "四演练后 /api/last 仍钉住甲路轮次",
              pinned.get("轮次") == pinned_round_after_A and pinned.get("工况编号") == "sine_safe",
              钉住轮次=pinned.get("轮次"), 工况=pinned.get("工况编号"))
    dom_after = run_dom_scenario("read", run_dir / "dom" / "read-A-after-drills.json", args.skip_dom, log, base)
    if dom_after is not None:
        res = dom_pointwise_checks(led, "演练隔离", dom_after, pinned_round_after_A, "sine_safe",
                                   CASE_SPEC["sine_safe"]["抽样"], run_dir, "演练后甲路")
        rec["cases"].setdefault("sine_safe", {})["dom_audit_after_drills"] = res["audit"]

    # ---- 2. 验收乙路：先读弦床开场，再求解 -> 接口 -> 闸列 -> 摘要 -> 安检 ----
    print("\n=== 验收乙路 Path B：读床开场 -> 再推进 sine -> 净化安检 ===")
    dom_B_open = run_dom_scenario("read", run_dir / "dom" / "read-B-opening.json", args.skip_dom, log, base)
    if dom_B_open is not None:
        op_audit = dom_B_open.get("audit") or {}
        led.check("乙路", "开场读取弦床抽样与当前钉住轮逐点一致",
                  op_audit.get("文本精确一致数") == CASE_SPEC["sine_safe"]["抽样"]
                  and op_audit.get("data精确一致数") == CASE_SPEC["sine_safe"]["抽样"],
                  审计=op_audit.get("文本精确一致数"), data=op_audit.get("data精确一致数"))
        rec["cases"].setdefault("sine_safe", {})["dom_audit_B_open"] = op_audit

    before = status_counts(http)
    st, B, http_ms, err = http.call("POST", "/api/solve", {"编号": "sine_safe"})
    if st != 200:
        print(f"Path B solve failed {st} {err}")
        return 2
    B_info = verify_solve_round(led, http, "乙路", B, "sine_safe")
    led.check("乙路", "乙路轮次晚于甲路轮次（时间错开）",
              int(B_info["round"][1:]) > int(A_info["round"][1:]),
              甲=A_info["round"], 乙=B_info["round"])
    after = status_counts(http)
    count_delta("乙路-推进求解(sine)", before, after, {"求解次数": 1, "安检次数": 0, "演练次数": 0})

    dom_B = run_dom_scenario("read", run_dir / "dom" / "read-B-sine.json", args.skip_dom, log, base)
    if dom_B is not None:
        res = dom_pointwise_checks(led, "乙路", dom_B, B_info["round"], "sine_safe",
                                   CASE_SPEC["sine_safe"]["抽样"], run_dir, "乙路正弦")
        lamps = {m["标题"]: m["灯"] for m in (dom_B["page"].get("闸列") or [])}
        for title in ("稳定比", "能量漂移", "对照误差"):
            led.check("乙路", f"DOM闸列灯[{title}]为过", lamps.get(title) == "过", 灯=lamps.get(title))
        rec["cases"]["sine_safe"]["dom_audit_B"] = res["audit"]

    st, exB, _, _ = http.call("GET", "/api/export")
    verify_export(led, "乙路", exB, B_info["round"], "sine_safe", B["结果"]["位移抽样"])

    # Path B final step: 净化安检, same round binding + clean.
    before = status_counts(http)
    st, B_asan, ams, err = http.call("POST", "/api/asan", {"编号": "sine_safe"}, timeout=180)
    if st != 200:
        led.check("乙路", "POST /api/asan 200", False, error=err)
    else:
        a = B_asan["结果"]
        rec["cases"]["sine_safe"]["asan"] = a
        rec["cases"]["sine_safe"]["green_round"] = B_info
        rec["cases"]["sine_safe"]["gates"] = B_info["gates"]
        led.check("乙路", "净化安检为净态", a.get("安检净") is True, 说明=a.get("安检说明"),
                  耗时毫秒=a.get("耗时毫秒"))
        led.check("乙路", "安检耗时合规", float(a.get("耗时毫秒") or 0) <= ASAN_MS_LIMIT,
                  耗时毫秒=a.get("耗时毫秒"), http毫秒=round(ams))
        rc = B_asan.get("轮次对账") or {}
        led.check("乙路", "安检与乙路求解同轮绑定", rc.get("同轮") is True and rc.get("安检轮次") == B_info["round"],
                  对账=rc)
        ag = (B_asan.get("门闩") or {}).get("内存安检") or {}
        led.check("乙路", "门闩[内存安检]净且通过", ag.get("通过") is True and ag.get("实际") == "净", 闸=ag)
    after = status_counts(http)
    count_delta("乙路-净化安检(sine)", before, after, {"求解次数": 0, "安检次数": 1, "演练次数": 0})

    dom_B_asan = run_dom_scenario("read", run_dir / "dom" / "read-B-asan.json", args.skip_dom, log, base)
    if dom_B_asan is not None:
        page = dom_B_asan.get("page") or {}
        rl = page.get("轮次对账行") or {}
        lamps, vals, mcls = meter_maps(page)
        led.check("乙路", "DOM同轮对账行=true 且内存安检净态(值=净/灯=过/牌ok)",
                  rl.get("同轮") == "true" and vals.get("内存安检") == "净"
                  and lamps.get("内存安检") == "过" and "ok" in (mcls.get("内存安检") or ""),
                  对账行=rl, 安检灯=lamps.get("内存安检"), 安检值=vals.get("内存安检"),
                  牌类=mcls.get("内存安检"))
        res = dom_pointwise_checks(led, "乙路", dom_B_asan, B_info["round"], "sine_safe",
                                   CASE_SPEC["sine_safe"]["抽样"], run_dir, "乙路安检后")
        rec["cases"]["sine_safe"]["dom_audit"] = res["audit"]

    # ---- 3. fine_mesh closed round + adjacent switch guard + ASan ---------- #
    print("\n=== fine_mesh 细网格弦：推进 -> 逐点 -> 切换警示 -> 净化安检 ===")
    before = status_counts(http)
    st, F, fms, err = http.call("POST", "/api/solve", {"编号": "fine_mesh"})
    if st != 200:
        print(f"fine solve failed {st} {err}")
        return 2
    F_info = verify_solve_round(led, http, "细网格", F, "fine_mesh")
    after = status_counts(http)
    count_delta("细网格-推进求解", before, after, {"求解次数": 1, "安检次数": 0, "演练次数": 0})

    st, exF, _, _ = http.call("GET", "/api/export")
    verify_export(led, "细网格", exF, F_info["round"], "fine_mesh", F["结果"]["位移抽样"])

    # Fresh probe App defaults to sine selection while the pinned round is fine:
    # the fixed UI must show the stale-context warning AND keep cells exact.
    dom_F = run_dom_scenario("read", run_dir / "dom" / "read-F-fine.json", args.skip_dom, log, base)
    if dom_F is not None:
        res = dom_pointwise_checks(led, "细网格", dom_F, F_info["round"], "fine_mesh",
                                   CASE_SPEC["fine_mesh"]["抽样"], run_dir, "细网格默认选中sine(警示态)")
        page = dom_F["page"]
        stage = page.get("弦床阶段") or {}
        led.check("细网格", "选切上下文不一致时显示陈旧警示",
                  stage.get("mismatch") == "true" and bool(page.get("上下文警示"))
                  and "细网格弦" in (page.get("上下文警示") or ""),
                  mismatch=stage.get("mismatch"), 警示=page.get("上下文警示"))
        rec["cases"]["fine_mesh"]["dom_audit"] = res["audit"]

    before = status_counts(http)
    st, F_asan, _, err = http.call("POST", "/api/asan", {"编号": "fine_mesh"}, timeout=180)
    if st == 200:
        a = F_asan["结果"]
        rec["cases"]["fine_mesh"]["asan"] = a
        rec["cases"]["fine_mesh"]["green_round"] = F_info
        rec["cases"]["fine_mesh"]["gates"] = F_info["gates"]
        led.check("细网格", "细网格净化安检净态", a.get("安检净") is True, 说明=a.get("安检说明"),
                  耗时毫秒=a.get("耗时毫秒"))
        rc = F_asan.get("轮次对账") or {}
        led.check("细网格", "细网格安检同轮绑定", rc.get("同轮") is True and rc.get("安检轮次") == F_info["round"],
                  对账=rc)
    else:
        led.check("细网格", "POST /api/asan fine 200", False, error=err)
    after = status_counts(http)
    count_delta("细网格-净化安检", before, after, {"求解次数": 0, "安检次数": 1, "演练次数": 0})

    dom_F_asan = run_dom_scenario("read", run_dir / "dom" / "read-F-asan.json", args.skip_dom, log, base)
    if dom_F_asan is not None:
        page = dom_F_asan.get("page") or {}
        rl = page.get("轮次对账行") or {}
        lamps, vals, mcls = meter_maps(page)
        led.check("细网格", "细网格DOM同轮+安检净态",
                  rl.get("同轮") == "true" and vals.get("内存安检") == "净"
                  and lamps.get("内存安检") == "过" and "ok" in (mcls.get("内存安检") or ""),
                  对账行=rl, 安检灯=lamps.get("内存安检"), 安检值=vals.get("内存安检"))

    rec["final_counts"] = status_counts(http)

    # ---- 4. Optional full real-button UI campaign (green voucher capture) - #
    ui_campaign_path = run_dir / "ui-campaign.json"
    if args.ui_campaign:
        print("\n=== 真实 UI 全旅程 campaign 探针（jsdom 点击） ===")
        ui = run_dom_scenario("campaign", ui_campaign_path, False, log, base)
        if ui is None:
            led.check("UI campaign", "探针运行", False)
        else:
            led.check("UI campaign", "campaign 探针 ok=true", ui.get("ok") is True, error=ui.get("error"))
            try:
                pa = ui["pathA"]
                led.check("UI campaign", "甲路真实点击 DOM 28 点全精确",
                          pa["audit"].get("文本精确一致数") == 28 and pa["audit"].get("data精确一致数") == 28,
                          审计=pa["audit"].get("文本精确一致数"))
                ua_round = pa["apiLast"]["最近求解"]["轮次"]
                for d in ui.get("drills", []):
                    led.check("UI campaign", f"演练 {d['演练编号']} 真实UI通过",
                              "通过" in (d.get("演练通过文本") or ""), 文本=d.get("演练通过文本"))
                    led.check("UI campaign", f"演练 {d['演练编号']} 未移动钉住轮次",
                              (d.get("演练后钉住轮次") or {}).get("轮次") == ua_round,
                              钉住=d.get("演练后钉住轮次"), 甲路轮次=ua_round)
                pb = ui["pathB"]
                pb_page = pb.get("pageAfterAsan") or {}
                pb_lamps, pb_vals, pb_cls = meter_maps(pb_page)
                pb_round = pb["apiLast"]["最近求解"]["轮次"]
                pb_asan_srv = (pb.get("apiLastAfterAsan") or {}).get("最近安检") or {}
                pb_line = pb_page.get("轮次对账行") or {}
                led.check("UI campaign", "乙路+安检后 DOM 28 点全精确且同轮净态",
                          pb.get("asanAudit", {}).get("data精确一致数") == 28
                          and pb_line.get("同轮") == "true"
                          and pb_line.get("安检轮次") == pb_round
                          and pb_vals.get("内存安检") == "净"
                          and "ok" in (pb_cls.get("内存安检") or ""),
                          对账=pb_page.get("轮次对账行"), 安检值=pb_vals.get("内存安检"),
                          等待记录=pb.get("asanRoundWait"))
                led.check("UI campaign", "乙路 campaign 安检服务端同轮绑定·净态·耗时合规",
                          pb_asan_srv.get("轮次") == pb_round
                          and pb_asan_srv.get("安检净") is True
                          and not pb_asan_srv.get("进程异常")
                          and isinstance(pb_asan_srv.get("耗时毫秒"), (int, float))
                          and pb_asan_srv["耗时毫秒"] <= ASAN_MS_LIMIT,
                          期望轮次=pb_round,
                          安检记录={k: pb_asan_srv.get(k) for k in
                                    ("轮次", "工况编号", "安检净", "耗时毫秒", "原始退出码", "进程异常", "摘要")})
                fsw = ui.get("fine_switch_stale", {})
                fpage = fsw.get("page") or {}
                led.check("UI campaign", "邻工况切换先见陈旧警示",
                          (fpage.get("弦床阶段") or {}).get("mismatch") == "true"
                          and bool(fpage.get("上下文警示")), 警示=fpage.get("上下文警示"))
                ff = ui["fine"]
                ff_page = ff.get("pageAfterAsan") or {}
                ff_lamps, ff_vals, ff_cls = meter_maps(ff_page)
                ff_round = ff["apiLast"]["最近求解"]["轮次"]
                ff_asan_srv = (ff.get("apiLastAfterAsan") or {}).get("最近安检") or {}
                ff_line = ff_page.get("轮次对账行") or {}
                led.check("UI campaign", "细网格推进后 DOM 27 点全精确+同轮安检净",
                          ff["audit"].get("data精确一致数") == 27
                          and ff_vals.get("内存安检") == "净"
                          and "ok" in (ff_cls.get("内存安检") or "")
                          and ff_line.get("同轮") == "true"
                          and ff_line.get("安检轮次") == ff_round,
                          审计=ff["audit"].get("data精确一致数"),
                          安检值=ff_vals.get("内存安检"), 对账=ff_page.get("轮次对账行"),
                          等待记录=ff.get("asanRoundWait"))
                led.check("UI campaign", "细网格 campaign 安检服务端同轮绑定·净态·耗时合规",
                          ff_asan_srv.get("轮次") == ff_round
                          and ff_asan_srv.get("安检净") is True
                          and not ff_asan_srv.get("进程异常")
                          and isinstance(ff_asan_srv.get("耗时毫秒"), (int, float))
                          and ff_asan_srv["耗时毫秒"] <= ASAN_MS_LIMIT,
                          期望轮次=ff_round,
                          安检记录={k: ff_asan_srv.get(k) for k in
                                    ("轮次", "工况编号", "安检净", "耗时毫秒", "原始退出码", "进程异常", "摘要")})
                # Campaign-owned counter deltas from the driver's mount status to
                # its final status: 3 bench solves (A/B/F) + 4 drill-internal
                # solves = +7 求解; 3 ASan runs (asan_clean drill + B + F) = +3
                # 安检; 4 drills = +4 演练. No subprocess fault may appear in the
                # campaign window (the driver now waits for each ASan round to land
                # before capturing finalStatus, so a late timeout is counted too).
                mount_st = ui.get("apiStatusMount") or {}
                final_st = ui.get("finalStatus") or {}
                led.check("UI campaign", "campaign 终态计数增量(求解+7/安检+3/演练+4)且无进程异常",
                          final_st.get("求解次数") == mount_st.get("求解次数", 0) + 7
                          and final_st.get("安检次数") == mount_st.get("安检次数", 0) + 3
                          and final_st.get("演练次数") == mount_st.get("演练次数", 0) + 4
                          and (final_st.get("进程异常") or 0) == (mount_st.get("进程异常") or 0),
                          挂载时=mount_st, 终态=final_st)
            except Exception as e:  # noqa: BLE001
                led.check("UI campaign", "campaign 结果断言无异常", False, error=repr(e))
            green_dir = ARCH / "green"
            green_dir.mkdir(exist_ok=True)
            shutil.copy2(ui_campaign_path, green_dir / "green-campaign.json")
            rec["ui_campaign"] = str(green_dir / "green-campaign.json")

    # ---- 5. Write machine artifacts + records ---------------------------- #
    verdict = {
        "generatedAt": now_local_iso(), "base": BASE, "runName": run_name,
        "all_ok": led.all_ok, "checkCount": len(led.checks),
        "failed": [c for c in led.checks if not c["ok"]],
        "checks": led.checks, "log": log,
    }
    (run_dir / "verdict.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "http-campaign.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    red_audit_path = ARCH / "red" / "red-audit-corrected.json"
    red_audit = json.loads(red_audit_path.read_text(encoding="utf-8")) if red_audit_path.exists() else None
    write_records(rec, verdict, red_audit)

    print("\n" + "=" * 72)
    print(f"核对 {len(led.checks)} 项；通过 {sum(1 for c in led.checks if c['ok'])}；"
          f"失败 {len(verdict['failed'])}；all_ok={led.all_ok}")
    print(f"产物目录：{run_dir}")
    if verdict["failed"]:
        for c in verdict["failed"][:20]:
            print(f"  FAIL {c['route']} :: {c['name']} :: {json.dumps(c['detail'], ensure_ascii=False)[:300]}")
        return 1
    print("全部硬性核对通过：甲乙双路同轮一致、四演练顺序正确、两工况闭合、计数递增、安检净态。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
