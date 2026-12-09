# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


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

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.data = self.root / "data-run"
        self.data.mkdir(parents=True, exist_ok=True)
        self.cpp = self.root / "cpp"
        self.build_n = self.cpp / "build-normal"
        self.build_a = self.cpp / "build-asan"

    def ensure_builds(self) -> dict[str, bool]:
        ok_n = self._cmake_build(self.build_n, asan=False)
        ok_a = self._cmake_build(self.build_a, asan=True)
        self._bin_normal = self.build_n / "wavecage_run"
        self._bin_asan = self.build_a / "wavecage_run"
        return {"普通编译": ok_n, "净化编译": ok_a}

    def _cmake_build(self, build_dir: Path, asan: bool) -> bool:
        build_dir.mkdir(parents=True, exist_ok=True)
        bin_path = build_dir / "wavecage_run"
        if bin_path.exists() and bin_path.stat().st_mtime >= (self.cpp / "CMakeLists.txt").stat().st_mtime:
            # still rebuild if any src newer — simple always configure once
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
        if disp:
            vals = [float(x) for x in disp.split(",") if x != ""]
            # sample up to 24 points evenly
            n = len(vals)
            step = max(1, n // 24)
            for i in range(0, n, step):
                samples.append({"序号": i, "位移": round(vals[i], 8)})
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

    def solve(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(False, case_id, time_limit_ms)
        self.stats.solve_count += 1
        self.stats.last_solve_ms = float(r.get("耗时毫秒") or 0)
        self._last_solve = r
        return r

    def asan_run(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(True, case_id, time_limit_ms)
        self.stats.asan_count += 1
        self.stats.last_asan_ms = float(r.get("耗时毫秒") or 0)
        self._last_asan = r
        return r
