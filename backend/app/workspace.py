# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


def now_iso() -> str:
    """Local ISO-8601 timestamp with millisecond precision (round sampling clock)."""
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


@dataclass
class Stats:
    solve_count: int = 0
    asan_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_solve_ms: float = 0.0
    last_asan_ms: float = 0.0


@dataclass
class WaveWorkspace:
    root: Path
    stats: Stats = field(default_factory=Stats)
    _last_solve: dict[str, Any] | None = None
    _last_asan: dict[str, Any] | None = None
    _bin_normal: Path | None = None
    _bin_asan: Path | None = None
    # Monotonic identity of explicit page-facing bench rounds (推进求解).
    round_seq: int = 0
    # Latest explicit bench solve per case, used to pair 净化安检 in the same round.
    bench_by_case: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.data = self.root / "data-run"
        self.data.mkdir(parents=True, exist_ok=True)
        self.cpp = self.root / "cpp"
        self.build_n = self.cpp / "build-normal"
        self.build_a = self.cpp / "build-asan"
        # TTL cache for the source-newest scan (drvfs stats are slow).
        self._src_newest_cache: float | None = None
        self._src_newest_at: float = 0.0

    def ensure_builds(self) -> dict[str, bool]:
        ok_n = self._cmake_build(self.build_n, asan=False)
        ok_a = self._cmake_build(self.build_a, asan=True)
        self._bin_normal = self.build_n / "wavecage_run"
        self._bin_asan = self.build_a / "wavecage_run"
        return {"普通编译": ok_n, "净化编译": ok_a}

    def _source_newest_mtime(self) -> float:
        # Only real source/build-input roots. Scanning the whole cpp tree also
        # walks build-*/ where CMakeCache.txt and *.cmake are rewritten on every
        # configure; treating those outputs as "sources" made the binary-vs-source
        # freshness test fail forever and triggered a full CMake reconfigure on
        # every request (the self-invalidating rebuild loop).
        now = time.monotonic()
        if self._src_newest_cache is not None and now - self._src_newest_at < 10.0:
            return self._src_newest_cache
        allowed = {".cpp", ".h", ".hpp", ".c", ".cc", ".txt", ".cmake"}
        candidates: list[Path] = [self.cpp / "CMakeLists.txt"]
        for sub in ("apps", "src", "include"):
            root = self.cpp / sub
            if root.is_dir():
                candidates.extend(p for p in root.rglob("*") if p.is_file())
        newest = 0.0
        for p in candidates:
            if p.suffix not in allowed:
                continue
            try:
                newest = max(newest, p.stat().st_mtime)
            except OSError:
                pass
        self._src_newest_cache = newest
        self._src_newest_at = now
        return newest

    def _cmake_build(self, build_dir: Path, asan: bool) -> bool:
        build_dir.mkdir(parents=True, exist_ok=True)
        bin_path = build_dir / "wavecage_run"
        # Fast path: the binary is already newer than every source and the build
        # tree is configured. The original code re-ran configure+build on every
        # status/solve call, which on a mounted filesystem added ~1 minute of
        # latency and made the gate lamp lead the sampled cells by a full refresh.
        if bin_path.exists() and (build_dir / "CMakeCache.txt").exists():
            try:
                if bin_path.stat().st_mtime >= self._source_newest_mtime():
                    return True
            except OSError:
                pass
        cmake = [
            "cmake",
            "-S",
            str(self.cpp),
            "-B",
            str(build_dir),
            f"-DWAVECAGE_ASAN={'ON' if asan else 'OFF'}",
        ]
        r1 = subprocess.run(cmake, capture_output=True, text=True)
        if r1.returncode != 0:
            return False
        r2 = subprocess.run(
            ["cmake", "--build", str(build_dir), "-j"],
            capture_output=True,
            text=True,
        )
        return r2.returncode == 0 and bin_path.exists()

    def tool_status(self) -> dict[str, bool]:
        gpp = subprocess.run(["g++", "--version"], capture_output=True, text=True)
        cmake = subprocess.run(["cmake", "--version"], capture_output=True, text=True)
        built = self.ensure_builds()
        return {
            "编译器": gpp.returncode == 0,
            "构建器": cmake.returncode == 0,
            "普通二进制": built["普通编译"],
            "净化二进制": built["净化编译"],
        }

    def _parse_kv(self, text: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for line in text.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        disp = out.get("位移表", "")
        samples: list[dict[str, Any]] = []
        full_table: list[float] = []
        sample_step = 1
        if disp:
            full_table = [float(x) for x in disp.split(",") if x != ""]
            # Sample evenly (the page renders every returned sample, so the
            # backend keeps a dense but bounded per-round grid).
            n = len(full_table)
            sample_step = max(1, n // 24)
            for i in range(0, n, sample_step):
                samples.append({"序号": i, "位移": round(full_table[i], 8)})
        yes = lambda s: s == "是"
        return {
            "工况编号": out.get("工况编号", ""),
            "工况标题": out.get("工况标题", ""),
            "总通过": yes(out.get("总通过", "否")),
            "空间步": float(out.get("空间步") or 0),
            "时间步": float(out.get("时间步") or 0),
            "稳定比": float(out.get("稳定比") or 0),
            "稳定比通过": yes(out.get("稳定比通过", "否")),
            "初能量": float(out.get("初能量") or 0),
            "末能量": float(out.get("末能量") or 0),
            "能量漂移": float(out.get("能量漂移") or 0),
            "能量通过": yes(out.get("能量通过", "否")),
            "最大对照误差": float(out.get("最大对照误差") or 0),
            "二范对照误差": float(out.get("二范对照误差") or 0),
            "对照通过": yes(out.get("对照通过", "否")),
            "耗时毫秒": float(out.get("耗时毫秒") or 0),
            "耗时通过": yes(out.get("耗时通过", "否")),
            "净化编译": yes(out.get("净化编译", "否")),
            "越界写": yes(out.get("越界写", "否")),
            "格点数": int(float(out.get("格点数") or 0)),
            "摘要": out.get("摘要", ""),
            # Full API displacement table for the round (per-point verification
            # against the C++ 位移表) plus the evenly sampled grid the page draws.
            "位移表": full_table,
            "抽样步长": sample_step,
            "位移抽样": samples,
            "原始退出码": None,
        }

    def _run_bin(self, asan: bool, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        self.ensure_builds()
        bin_path = self._bin_asan if asan else self._bin_normal
        assert bin_path is not None
        env = os.environ.copy()
        if asan:
            env["ASAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:detect_leaks=0"
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [
                    str(bin_path),
                    "--case",
                    case_id,
                    "--format",
                    "kv",
                    "--time-limit-ms",
                    str(time_limit_ms),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=max(5.0, time_limit_ms / 1000.0 + 5.0),
            )
        except subprocess.TimeoutExpired:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "求解超时",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
                "位移表": [],
            }
        except OSError:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "进程未能启动",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
                "位移表": [],
            }

        ms = (time.perf_counter() - t0) * 1000
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        asan_hit = bool(
            re.search(r"ERROR: AddressSanitizer|AddressSanitizer:", text)
            or proc.returncode in (66, 1)
            and asan
            and "AddressSanitizer" in text
        )
        # OOB drill: asan should catch
        if asan and ("AddressSanitizer" in text or proc.returncode < 0):
            asan_hit = True

        parsed = self._parse_kv(proc.stdout or "")
        parsed["耗时毫秒"] = round(ms, 3)
        parsed["原始退出码"] = proc.returncode
        parsed["进程异常"] = proc.returncode < 0
        if parsed["进程异常"]:
            self.stats.process_faults += 1

        if asan:
            # clean means no asan report and process not aborted by asan
            clean = (not asan_hit) and proc.returncode >= 0 and "AddressSanitizer" not in text
            # for oob case, clean should be False
            if "越界写" in (proc.stdout or "") and "越界写=是" in (proc.stdout or ""):
                # if asan didn't fire (unlikely with -fsanitize), still mark unclean when oob flag set and returncode!=0
                if asan_hit or proc.returncode != 0:
                    clean = False
            parsed["安检净"] = clean
            parsed["安检说明"] = "内存安检未报非法访问" if clean else "内存安检发现异常或进程非正常结束"
            if asan_hit:
                parsed["总通过"] = False
                parsed["摘要"] = (parsed.get("摘要") or "") + "；安检红"
        else:
            parsed["安检净"] = None
            parsed["安检说明"] = "本次为普通编译，未跑净化安检"

        return parsed

    def solve(
        self,
        case_id: str,
        time_limit_ms: float,
        *,
        bench: bool = True,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Run one normal-build solve.

        bench=True  -> an explicit page 推进求解 round: mint a monotonic 轮次 id,
                       sample timestamp and publish it as the pinned last round.
        bench=False -> a drill-internal solve: still accumulates the solve shift
                       counter, but never overwrites the page's pinned round.
        """
        r = self._run_bin(False, case_id, time_limit_ms)
        self.stats.solve_count += 1
        self.stats.last_solve_ms = float(r.get("耗时毫秒") or 0)
        r["采样时刻"] = now_iso()
        if bench:
            self.round_seq += 1
            rid = f"R{self.round_seq:04d}"
            r["轮次"] = rid
            r["轮次号"] = self.round_seq
            self._last_solve = r
            self.bench_by_case[case_id] = r
        else:
            r["轮次"] = None
            r["归属演练"] = origin or "drill"
        return r

    def asan_run(
        self,
        case_id: str,
        time_limit_ms: float,
        *,
        bind_round: str | None = None,
        bench: bool = True,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Run one ASan build security check.

        bench=True  -> explicit page 净化安检: publish as the latest security
                       result and bind it to the same-case bench round.
        bench=False -> drill-internal 安检净跑: counted and returned to the drill
                       response only; it cannot rewrite the page's security round.
        """
        r = self._run_bin(True, case_id, time_limit_ms)
        self.stats.asan_count += 1
        self.stats.last_asan_ms = float(r.get("耗时毫秒") or 0)
        r["采样时刻"] = now_iso()
        if bench:
            if bind_round is None and self._last_solve and self._last_solve.get("工况编号") == case_id:
                bind_round = self._last_solve.get("轮次")
            r["轮次"] = bind_round
            r["配对工况"] = case_id
            self._last_asan = r
        else:
            r["轮次"] = bind_round
            r["归属演练"] = origin or "drill"
        return r
