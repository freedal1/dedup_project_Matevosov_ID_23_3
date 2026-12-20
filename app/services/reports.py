from pathlib import Path
from typing import Dict, Optional
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sqlalchemy.orm import Session

from app.models import FileRecord, DuplicateGroup, DedupOperation


def build_project_metrics(db: Session, project_id: int) -> Dict:
    files = db.query(FileRecord).filter(FileRecord.project_id == project_id).all()
    groups = db.query(DuplicateGroup).filter(DuplicateGroup.project_id == project_id).all()
    ops = (
        db.query(DedupOperation)
        .filter(
            DedupOperation.project_id == project_id,
            DedupOperation.mode == "link_replace",
            DedupOperation.status == "completed",
        )
        .all()
    )

    total_logical = int(sum(f.size_bytes or 0 for f in files))
    unique_blobs_map = {}
    for f in files:
        if f.sha256_hash not in unique_blobs_map:
            unique_blobs_map[f.sha256_hash] = int(f.size_bytes or 0)
    unique_physical = int(sum(unique_blobs_map.values()))

    exact_groups = [g for g in groups if g.group_type == "exact"]
    similar_groups = [g for g in groups if g.group_type == "similar"]
    reclaimable = int(max(0, total_logical - unique_physical))
    actually_saved = int(sum(o.saved_bytes or 0 for o in ops))
    savings_pct = round((reclaimable / total_logical) * 100, 2) if total_logical > 0 else 0.0

    if files:
        df = pd.DataFrame([
            {
                "extension": f.extension or "(без расширения)",
                "size_bytes": int(f.size_bytes or 0),
                "sha256": f.sha256_hash,
                "is_deduplicated": bool(f.is_deduplicated),
            }
            for f in files
        ])
        by_ext = []
        for ext, sub in df.groupby("extension"):
            logical_sz = int(sub["size_bytes"].sum())
            unique_sz = int(sub.drop_duplicates(subset=["sha256"])["size_bytes"].sum())
            by_ext.append({
                "extension": ext,
                "files_count": int(len(sub)),
                "logical_bytes": logical_sz,
                "unique_bytes": unique_sz,
                "duplicate_bytes": max(0, logical_sz - unique_sz),
            })
        by_ext.sort(key=lambda x: x["duplicate_bytes"], reverse=True)
    else:
        by_ext = []

    return {
        "project_id": project_id,
        "total_files": len(files),
        "unique_blobs": len(unique_blobs_map),
        "exact_groups_count": len(exact_groups),
        "similar_groups_count": len(similar_groups),
        "total_logical_bytes": total_logical,
        "logical_kb": round(total_logical / 1024.0, 2),
        "physical_bytes": unique_physical,
        "unique_physical_bytes": unique_physical,
        "reclaimable_bytes": reclaimable,
        "saved_bytes": actually_saved,
        "actually_saved_bytes": actually_saved,
        "saved_kb": round(actually_saved / 1024.0, 2),
        "savings_pct": savings_pct,
        "savings_percent": savings_pct,
        "by_extension": by_ext,
    }


def export_duplicates_csv(db: Session, project_id: int, out_path: Path) -> Path:
    files = db.query(FileRecord).filter(FileRecord.project_id == project_id).all()
    rows = [
        {
            "ID": f.id,
            "Файл": f.filename,
            "Путь": f.logical_path,
            "Расширение": f.extension,
            "Размер (Б)": f.size_bytes,
            "SHA-256": f.sha256_hash,
            "Версия": f.version_tag,
            "Актуальная": "Да" if f.is_latest_version else "Нет",
            "ID группы": f.duplicate_group_id or "",
            "Дедуплицирован": "Да" if f.is_deduplicated else "Нет",
        }
        for f in files
    ]
    df = pd.DataFrame(rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return out_path


def generate_savings_chart(db: Session, project_id: int, chart_path: Optional[Path] = None) -> Path:
    metrics = build_project_metrics(db, project_id)
    if chart_path is None:
        chart_path = Path(__file__).resolve().parent.parent / "static" / "charts" / f"savings_project_{project_id}.png"
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.2), dpi=150)

    labels = ["Исходный объём", "Уникальные данные", "Дубликаты (экономия)"]
    values_kb = [
        metrics["total_logical_bytes"] / 1024.0,
        metrics["physical_bytes"] / 1024.0,
        metrics["reclaimable_bytes"] / 1024.0,
    ]
    colors = ["#2c5282", "#2f855a", "#c05621"]
    bars = axes[0].bar(labels, values_kb, color=colors, width=0.52)
    axes[0].set_title("Распределение объёма хранилища (КБ)", fontsize=10, fontweight="bold")
    axes[0].set_ylabel("Объём, КБ", fontsize=9)
    axes[0].grid(axis="y", linestyle="--", alpha=0.4)
    axes[0].tick_params(axis="x", labelsize=8)
    max_v = max(values_kb) if values_kb else 0.0
    for bar, val in zip(bars, values_kb):
        axes[0].text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max_v * 0.02 + 0.05,
            f"{val:.2f} КБ",
            ha="center", va="bottom", fontsize=8,
        )

    by_ext = metrics.get("by_extension", [])
    if by_ext:
        exts = [x["extension"] for x in by_ext[:6]]
        uniq_kb = [x["unique_bytes"] / 1024.0 for x in by_ext[:6]]
        dup_kb = [x["duplicate_bytes"] / 1024.0 for x in by_ext[:6]]
        axes[1].bar(exts, uniq_kb, label="Уникальные", color="#2f855a", width=0.5)
        axes[1].bar(exts, dup_kb, bottom=uniq_kb, label="Дубликаты", color="#dd6b20", width=0.5)
        axes[1].set_title("Дубликаты по типам проектных файлов", fontsize=10, fontweight="bold")
        axes[1].set_ylabel("Объём, КБ", fontsize=9)
        axes[1].legend(fontsize=8)
        axes[1].grid(axis="y", linestyle="--", alpha=0.4)
        axes[1].tick_params(axis="x", labelsize=8)
    else:
        axes[1].text(0.5, 0.5, "Нет загруженных файлов", ha="center", va="center", fontsize=9)
        axes[1].set_title("Дубликаты по типам файлов", fontsize=10, fontweight="bold")

    plt.tight_layout()
    plt.savefig(chart_path)
    plt.close(fig)
    return chart_path
