"""Генерація графіків продуктивності (Execution Time, Speedup, Workers Scaling, I/O & Memory) для звіту ЛР №9."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def render_terminal_screenshot(text: str, output_path: Path, *, title: str = "PowerShell — Python 3.12") -> None:
    """Рендерить текстовий вивід консолі у вигляді чіткого термінального скріншота PNG."""
    lines = text.rstrip("\n").splitlines()
    if len(lines) > 58:
        lines = lines[:57] + ["..."]
    max_cols = max((len(line) for line in lines), default=80)

    fig_width = max(11.5, min(16.5, max_cols * 0.105))
    fig_height = max(4.8, len(lines) * 0.24 + 1.1)

    fig, ax = plt.subplots(figsize=(fig_width, fig_height), dpi=160)
    fig.patch.set_facecolor("#0f172a")
    ax.set_facecolor("#0f172a")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Верхня панель вікна термінала
    header_y = 1.0 - (0.55 / fig_height)
    ax.add_patch(
        plt.Rectangle((0, header_y), 1, 1 - header_y, transform=ax.transAxes, color="#1e293b", zorder=2)
    )
    for idx, color in enumerate(("#ef4444", "#f59e0b", "#22c55e")):
        ax.plot(0.022 + idx * 0.018, (1.0 + header_y) / 2, "o", color=color, markersize=7, transform=ax.transAxes, zorder=3)
    ax.text(
        0.5,
        (1.0 + header_y) / 2,
        title,
        color="#cbd5e1",
        fontsize=10,
        fontweight="bold",
        ha="center",
        va="center",
        family="monospace",
        transform=ax.transAxes,
        zorder=3,
    )

    body_top = header_y - 0.025
    line_step = (body_top - 0.03) / max(len(lines), 1)

    for idx, line in enumerate(lines):
        y_pos = body_top - idx * line_step
        color = "#e2e8f0"
        if "PASSED" in line or "Speedup:" in line or "100%" in line:
            color = "#4ade80"
        elif line.startswith("===") or line.startswith("---"):
            color = "#38bdf8"
        elif "bottleneck" in line.lower() or "втрачено" in line.lower() or "Rollback" in line:
            color = "#fbbf24"
        ax.text(
            0.02,
            y_pos,
            line,
            color=color,
            fontsize=8.6,
            family="monospace",
            va="top",
            ha="left",
            transform=ax.transAxes,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight", pad_inches=0.08, facecolor=fig.get_facecolor())
    plt.close(fig)


def generate_benchmark_charts(summary_json_path: Path, screenshots_dir: Path) -> list[Path]:
    """Будує графіки часу виконання, коефіцієнта прискорення, масштабування workers та I/O."""
    data = json.loads(summary_json_path.read_text(encoding="utf-8"))
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Segoe UI"]
    plt.rcParams["axes.unicode_minus"] = False

    created: list[Path] = []
    main_rows = data["main_results"]
    large_size = max(r["dataset"] for r in main_rows)
    large_rows = [r for r in main_rows if r["dataset"] == large_size]

    # 1. Графік Execution Time (1 000 000 оцінок + порівняння датасетів)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.4), dpi=160)
    methods = [r["method"] for r in large_rows]
    times = [r["mean_s"] for r in large_rows]
    colors = ["#64748b", "#f59e0b", "#3b82f6", "#10b981", "#059669"]

    bars = ax1.barh(methods[::-1], times[::-1], color=colors[::-1], edgecolor="#1e293b", height=0.58)
    ax1.set_xlabel("Середній час виконання, с (менше — краще)", fontsize=10.5)
    ax1.set_title(f"Час виконання аналітики ({large_size:,} оцінок)", fontsize=11.5, fontweight="bold")
    ax1.grid(axis="x", linestyle="--", alpha=0.45)
    max_t = max(times)
    ax1.set_xlim(0, max_t * 1.24)
    for bar, val in zip(bars, times[::-1]):
        ax1.text(val + max_t * 0.02, bar.get_y() + bar.get_height() / 2, f"{val:.4f} с", va="center", fontsize=9.5, fontweight="bold")

    sizes = sorted({r["dataset"] for r in main_rows})
    x = np.arange(len(sizes))
    width = 0.2
    core_methods = [("Sequential", "#64748b"), ("Threads", "#f59e0b"), ("Processes", "#3b82f6"), ("NumPy", "#10b981")]
    for idx, (m_name, col) in enumerate(core_methods):
        m_vals = [next(r["mean_s"] for r in main_rows if r["dataset"] == sz and r["method"] == m_name) for sz in sizes]
        ax2.bar(x + (idx - 1.5) * width, m_vals, width=width, label=m_name, color=col, edgecolor="#1e293b")

    ax2.set_yscale("log")
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{sz:,}" for sz in sizes])
    ax2.set_xlabel("Розмір датасету (кількість оцінок)", fontsize=10.5)
    ax2.set_ylabel("Час виконання, с (лог. шкала)", fontsize=10.5)
    ax2.set_title("Час виконання залежно від розміру даних", fontsize=11.5, fontweight="bold")
    ax2.grid(axis="y", linestyle="--", alpha=0.45)
    ax2.legend(fontsize=9)

    fig.tight_layout()
    exec_path = screenshots_dir / "execution_time.png"
    fig.savefig(exec_path, dpi=160)
    plt.close(fig)
    created.append(exec_path)

    # 2. Графік Speedup та масштабування Workers (1, 2, 4, 8)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.4), dpi=160)
    speedups = [r["speedup"] for r in large_rows]
    bars2 = ax1.bar(methods, speedups, color=colors, edgecolor="#1e293b", width=0.55)
    ax1.axhline(1.0, color="#ef4444", linestyle="--", linewidth=1.2, label="Baseline (1.00x)")
    ax1.set_ylabel("Коефіцієнт прискорення Speedup (×)", fontsize=10.5)
    ax1.set_title(f"Коефіцієнт прискорення ({large_size:,} оцінок)", fontsize=11.5, fontweight="bold")
    ax1.tick_params(axis="x", rotation=18)
    ax1.grid(axis="y", linestyle="--", alpha=0.45)
    max_sp = max(speedups)
    ax1.set_ylim(0, max_sp * 1.18)
    for bar, sp in zip(bars2, speedups):
        ax1.text(bar.get_x() + bar.get_width() / 2, sp + max_sp * 0.02, f"{sp:.2f}×", ha="center", fontsize=9.5, fontweight="bold")
    ax1.legend(fontsize=9)

    scaling = data["workers_scaling"]
    w_vals = [r["workers"] for r in scaling]
    th_sp = [r["threadpool_speedup"] for r in scaling]
    mp_sp = [r["processpool_speedup"] for r in scaling]

    ax2.plot(w_vals, mp_sp, marker="o", linewidth=2.4, markersize=8, color="#2563eb", label="ProcessPoolExecutor (CPU-bound)")
    ax2.plot(w_vals, th_sp, marker="s", linewidth=2.4, markersize=8, color="#d97706", label="ThreadPoolExecutor (GIL-bound)")
    ax2.axhline(1.0, color="#94a3b8", linestyle=":", linewidth=1.3)
    for w, m_val, t_val in zip(w_vals, mp_sp, th_sp):
        ax2.annotate(f"{m_val:.2f}×", (w, m_val), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=9, color="#1d4ed8", fontweight="bold")
        ax2.annotate(f"{t_val:.2f}×", (w, t_val), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=9, color="#b45309", fontweight="bold")

    ax2.set_xticks(w_vals)
    ax2.set_xlabel("Кількість workers (потоків / процесів)", fontsize=10.5)
    ax2.set_ylabel("Speedup відносно Sequential (×)", fontsize=10.5)
    ax2.set_title("Масштабованість: Threads vs Processes (GIL ефект)", fontsize=11.5, fontweight="bold")
    ax2.set_ylim(0, max(max(mp_sp), 1.5) * 1.25)
    ax2.grid(True, linestyle="--", alpha=0.45)
    ax2.legend(fontsize=9.5)

    fig.tight_layout()
    speedup_path = screenshots_dir / "speedup_chart.png"
    fig.savefig(speedup_path, dpi=160)
    plt.close(fig)
    created.append(speedup_path)

    # 3. Графік I/O-bound імпорту файлів та споживання пам'яті Python list vs NumPy
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=160)
    io_rows = data["io_results"]
    io_labels = [f"Seq (1)" if r["workers"] == 1 else f"Threads ({r['workers']})" for r in io_rows]
    io_times = [r["mean_s"] for r in io_rows]
    io_sps = [r["speedup"] for r in io_rows]
    io_colors = ["#64748b"] + ["#0ea5e9"] * (len(io_rows) - 1)

    b_io = ax1.bar(io_labels, io_times, color=io_colors, edgecolor="#1e293b", width=0.52)
    ax1.set_ylabel("Час імпорту 32 CSV-файлів, с", fontsize=10.5)
    ax1.set_title("I/O-bound імпорт файлів оцінок (ThreadPoolExecutor)", fontsize=11.5, fontweight="bold")
    ax1.grid(axis="y", linestyle="--", alpha=0.45)
    ax1.set_ylim(0, max(io_times) * 1.22)
    for bar, t_v, sp_v in zip(b_io, io_times, io_sps):
        ax1.text(bar.get_x() + bar.get_width() / 2, t_v + max(io_times) * 0.02, f"{t_v:.3f}с\n({sp_v:.1f}×)", ha="center", fontsize=8.8, fontweight="bold")

    mem = data["memory_comparison"]
    mem_labels = ["Python Lists\n(list[int] + list[float])", "NumPy Arrays\n(int32 + float64)"]
    mem_vals = [mem["python_current_mb"], mem["numpy_current_mb"]]
    b_mem = ax2.bar(mem_labels, mem_vals, color=["#ef4444", "#10b981"], edgecolor="#1e293b", width=0.45)
    ax2.set_ylabel("Використання пам'яті (tracemalloc), MB", fontsize=10.5)
    ax2.set_title(f"Споживання пам'яті для {mem['count']:,} записів оцінок", fontsize=11.5, fontweight="bold")
    ax2.grid(axis="y", linestyle="--", alpha=0.45)
    ax2.set_ylim(0, max(mem_vals) * 1.24)
    for bar, m_v in zip(b_mem, mem_vals):
        ax2.text(bar.get_x() + bar.get_width() / 2, m_v + max(mem_vals) * 0.03, f"{m_v:.2f} MB", ha="center", fontsize=10, fontweight="bold")

    fig.tight_layout()
    io_mem_path = screenshots_dir / "io_and_memory.png"
    fig.savefig(io_mem_path, dpi=160)
    plt.close(fig)
    created.append(io_mem_path)

    return created


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    generate_benchmark_charts(
        root / "benchmarks" / "results" / "summary.json",
        root / "report" / "screenshots",
    )
