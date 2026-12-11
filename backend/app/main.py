# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import CASES, DRILLS
from .workspace import WaveWorkspace

ROOT = Path(
    os.environ.get("弦笼目录")
    or os.environ.get("WAVECAGE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SOLVE_MS_LIMIT = float(os.environ.get("求解耗时上限毫秒") or 15000)
ASAN_MS_LIMIT = float(os.environ.get("安检耗时上限毫秒") or 30000)

app = FastAPI(title="弦笼")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = WaveWorkspace(ROOT)


class CaseBody(BaseModel):
    编号: str = Field(min_length=1)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _gates(solve: dict[str, Any] | None, asan: dict[str, Any] | None) -> dict[str, Any]:
    """Aggregate the gate column for ONE paired round.

    The two arguments must belong to the same bench round. Callers that read the
    workspace singleton (``/api/last``) pass ``ws._last_solve`` /
    ``ws._last_asan`` explicitly; drill responses pass their own internal runs so
    a side drill can never pair its verdict with the page's pinned round.
    """
    s = solve or {}
    a = asan
    faults = ws.stats.process_faults
    solve_ms = float(s.get("耗时毫秒") or 0)
    asan_ms = float((a or {}).get("耗时毫秒") or 0) if a else 0.0
    asan_clean = (a or {}).get("安检净")
    return {
        "进程异常": {
            "通过": faults == 0,
            "实际": faults,
            "上限": 0,
            "说明": "求解/安检不得异常退出",
        },
        "稳定比": {
            "通过": bool(s.get("稳定比通过")),
            "实际": s.get("稳定比"),
            "说明": "稳定比须落在门内",
        },
        "能量漂移": {
            "通过": bool(s.get("能量通过")),
            "实际": s.get("能量漂移"),
            "说明": "能量漂移须落在门内",
        },
        "对照误差": {
            "通过": bool(s.get("对照通过")),
            "实际": s.get("最大对照误差"),
            "说明": "与参考解最大误差须落在门内",
        },
        "求解耗时": {
            "通过": solve_ms <= SOLVE_MS_LIMIT if s else False,
            "实际毫秒": round(solve_ms, 2),
            "上限毫秒": SOLVE_MS_LIMIT,
            "说明": "单次求解耗时",
        },
        "内存安检": {
            "通过": bool(asan_clean) if asan_clean is not None else False,
            "实际": "净" if asan_clean else ("未跑" if asan_clean is None else "红"),
            "说明": "净化编译下不得非法访问",
        },
        "安检耗时": {
            "通过": (asan_ms <= ASAN_MS_LIMIT) if a else False,
            "实际毫秒": round(asan_ms, 2) if a else None,
            "上限毫秒": ASAN_MS_LIMIT,
            "说明": "单次安检耗时",
        },
    }


def _round_reconcile(solve: dict[str, Any] | None, asan: dict[str, Any] | None) -> dict[str, Any]:
    sr = (solve or {}).get("轮次")
    ar = (asan or {}).get("轮次")
    return {
        "求解轮次": sr,
        "安检轮次": ar,
        "同轮": bool(sr and ar and sr == ar),
        "求解工况": (solve or {}).get("工况编号"),
        "安检工况": (asan or {}).get("工况编号") or (asan or {}).get("配对工况"),
    }


def _shift_counts() -> dict[str, int]:
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
    }


@app.on_event("startup")
def _startup() -> None:
    ws.ensure_builds()


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "弦笼"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "工况数": len(CASES),
        "编译器就绪": tools["编译器"],
        "构建器就绪": tools["构建器"],
        "普通二进制就绪": tools["普通二进制"],
        "净化二进制就绪": tools["净化二进制"],
        "说明": "弦笼实验台运行中。左侧弦册选工况，中间弦床看轮廓，右侧闸列看裁决，底栏跑演练与摘要。",
    }


@app.get("/api/catalog")
def catalog():
    return {"工况": CASES, "演练": DRILLS}


@app.post("/api/solve")
def solve(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    r = ws.solve(body.编号, SOLVE_MS_LIMIT)
    return {
        "结果": r,
        "门闩": _gates(r, None),
        "轮次对账": _round_reconcile(r, None),
        "班次": _shift_counts(),
    }


@app.post("/api/asan")
def asan(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    # Pair the security check with the latest explicit bench round OF THE SAME
    # CASE, so a different case's old table can never be stamped as this round.
    bench = ws.bench_by_case.get(body.编号)
    if bench is None and ws._last_solve and ws._last_solve.get("工况编号") == body.编号:
        bench = ws._last_solve
    bind_round = bench.get("轮次") if bench else None
    r = ws.asan_run(body.编号, ASAN_MS_LIMIT, bind_round=bind_round, bench=True)
    return {
        "结果": r,
        "门闩": _gates(bench, r),
        "轮次对账": _round_reconcile(bench, r),
        "班次": _shift_counts(),
    }


@app.post("/api/drill")
def drill(body: DrillBody):
    d = next((x for x in DRILLS if x["编号"] == body.编号), None)
    if not d:
        raise HTTPException(400, "未知演练")
    case_id = d["工况"]
    # Drill-internal runs accumulate shift counters but stay inside the drill
    # response: they must not rewrite the page's pinned bench round / summary.
    solve_r = ws.solve(case_id, SOLVE_MS_LIMIT, bench=False, origin=d["编号"])
    asan_r = None
    if d.get("要安检"):
        asan_r = ws.asan_run(
            case_id, ASAN_MS_LIMIT, bench=False, origin=d["编号"]
        )
    ws.stats.drill_count += 1

    checks = []
    if "期望总通过" in d:
        checks.append(("总通过", bool(solve_r.get("总通过")) == bool(d["期望总通过"])))
    if d.get("期望稳定比红"):
        checks.append(("稳定比红", not bool(solve_r.get("稳定比通过"))))
    if "期望安检净" in d and asan_r is not None:
        checks.append(("安检净", bool(asan_r.get("安检净")) == bool(d["期望安检净"])))
    passed = all(ok for _, ok in checks) if checks else bool(solve_r.get("总通过"))

    return {
        "演练": d,
        "求解": solve_r,
        "安检": asan_r,
        "核对": [{"项": k, "通过": v} for k, v in checks],
        "演练通过": passed,
        "门闩": _gates(solve_r, asan_r),
        "轮次对账": _round_reconcile(solve_r, asan_r),
        "班次": _shift_counts(),
    }


@app.get("/api/last")
def last():
    return {
        "最近求解": ws._last_solve,
        "最近安检": ws._last_asan,
        "门闩": _gates(ws._last_solve, ws._last_asan),
        "轮次对账": _round_reconcile(ws._last_solve, ws._last_asan),
        "班次": _shift_counts(),
    }


@app.get("/api/export")
def export():
    s = ws._last_solve or {}
    a = ws._last_asan or {}
    samples = s.get("位移抽样") or []
    round_id = s.get("轮次") or "（尚未推进轮次）"
    ts = s.get("采样时刻") or "—"
    point_tokens = " ".join(f"#{p.get('序号')}={p.get('位移')}" for p in samples)
    reconcile = _round_reconcile(ws._last_solve, ws._last_asan)
    lines = [
        "弦况摘要",
        f"轮次：{round_id}　采样时刻：{ts}",
        f"工况：{s.get('工况标题') or '（尚未求解）'}（{s.get('工况编号') or '—'}）",
        f"总通过：{'是' if s.get('总通过') else '否'}",
        f"稳定比：{s.get('稳定比')}（{'过' if s.get('稳定比通过') else '红'}）",
        f"能量漂移：{s.get('能量漂移')}（{'过' if s.get('能量通过') else '红'}）",
        f"最大对照误差：{s.get('最大对照误差')}（{'过' if s.get('对照通过') else '红'}）",
        f"求解耗时：{s.get('耗时毫秒')} ms（门限 {SOLVE_MS_LIMIT:g} ms）",
        f"净化安检：{a.get('安检说明') or '未跑'}",
        f"安检轮次：{a.get('轮次') or '—'}（与求解轮次{'同轮' if reconcile['同轮'] else '未同轮/未跑'}）",
        f"格点抽样：共 {len(samples)} 点，与弦床抽样格、接口位移抽样同轮逐点一致",
        point_tokens,
        f"摘要：{s.get('摘要') or ''}",
        f"班次计数：求解 {ws.stats.solve_count}；安检 {ws.stats.asan_count}；演练 {ws.stats.drill_count}",
    ]
    return {"文本": "\n".join(lines), "行": lines, "轮次": s.get("轮次"), "采样时刻": s.get("采样时刻")}
