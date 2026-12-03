import argparse
import json
import platform
import sys
import matplotlib
matplotlib.use("Agg")  # บังคับรันแบบไม่เปิดหน้าต่าง GUI เพื่อไม่ให้รบกวน stdout ของตัวตรวจ
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import pandas as pd
from pydantic import BaseModel, field_validator

# ตั้งค่าฟอนต์ภาษาไทยตามระบบปฏิบัติการ (ป้องกันสี่เหลี่ยม □□□)
if platform.system() == "Windows":
    plt.rcParams["font.family"] = "Tahoma"
elif platform.system() == "Darwin":
    plt.rcParams["font.family"] = "Thonburi"
else:
    plt.rcParams["font.family"] = "DejaVu Sans"
plt.rcParams["axes.unicode_minus"] = False

THEME_MAP = {
    "5": "Organizational",
    "6": "People",
    "7": "Physical",
    "8": "Technological",
}
THEME_ORDER = ["Organizational", "People", "Physical", "Technological"]
REQUIRED_COLUMNS = {"control_id", "status", "evidence"}


class percentage(BaseModel):
    Organizational: float = 0.0
    People: float = 0.0
    Physical: float = 0.0
    Technological: float = 0.0

    @field_validator("*")
    @classmethod
    def check_digit(cls, v: float) -> float:
        return round(v, 1)


def analyze_csv(csv_file: str) -> dict:
    """อ่านและทำความสะอาดข้อมูล พร้อมคำนวณตัวเลขกระทบยอดกับข้อมูลดิบ"""
    df_raw = pd.read_csv(csv_file, dtype=str)
    df_raw.columns = df_raw.columns.str.strip().str.lower()

    # ตรวจสอบคอลัมน์บังคับ
    missing_cols = REQUIRED_COLUMNS - set(df_raw.columns)
    if missing_cols:
        raise ValueError(f"Missing required column(s): {', '.join(sorted(missing_cols))}")

    raw_row_count = len(df_raw)

    df = df_raw.copy()
    df["control_id"] = df["control_id"].fillna("").str.strip()
    df["status_clean"] = df["status"].fillna("").str.strip().str.lower()
    df["evidence_clean"] = df["evidence"].fillna("").str.strip()
    df["theme"] = df["control_id"].str.split(".").str[0].map(THEME_MAP)

    # คัดเฉพาะข้อที่อยู่ในหมวดมาตรฐาน 5.x - 8.x (ตัดรหัสแปลกปลอมเช่น 9.1 ออก)
    valid_df = df[df["theme"].notna()].copy()
    excluded_count = raw_row_count - len(valid_df)

    # จำแนกสถานะย่อยให้ครบทุกกรณีเพื่อใช้กระทบยอด 100%
    valid_df["is_done"] = (valid_df["status_clean"] == "implemented") & (
        valid_df["evidence_clean"] != ""
    )
    valid_df["is_missing_ev"] = (valid_df["status_clean"] == "implemented") & (
        valid_df["evidence_clean"] == ""
    )
    valid_df["is_partial"] = valid_df["status_clean"] == "partial"
    valid_df["is_not_started"] = ~(
        valid_df["is_done"] | valid_df["is_missing_ev"] | valid_df["is_partial"]
    )

    # คำนวณเปอร์เซ็นต์รายหมวดสำหรับส่งเข้า Pydantic
    raw_scores = (valid_df.groupby("theme")["is_done"].mean() * 100).to_dict()

    # สรุปรายละเอียดรายหมวดหมู่สำหรับตารางกระทบยอดและกราฟ
    theme_stats = []
    for theme in THEME_ORDER:
        sub = valid_df[valid_df["theme"] == theme]
        total = len(sub)
        passed = int(sub["is_done"].sum())
        missing_ev = int(sub["is_missing_ev"].sum())
        partial = int(sub["is_partial"].sum())
        not_started = int(sub["is_not_started"].sum())
        pct = round((passed / total) * 100, 1) if total > 0 else 0.0

        theme_stats.append(
            {
                "theme": theme,
                "total": total,
                "passed": passed,
                "missing_ev": missing_ev,
                "partial": partial,
                "not_started": not_started,
                "pct": pct,
            }
        )

    stats_df = pd.DataFrame(theme_stats)

    # บังคับตรวจสอบยอดรวม (Reconciliation Check) ก่อนส่งข้อมูลต่อ
    assert stats_df["total"].sum() + excluded_count == raw_row_count
    assert (
        stats_df["passed"].sum()
        + stats_df["missing_ev"].sum()
        + stats_df["partial"].sum()
        + stats_df["not_started"].sum()
        == len(valid_df)
    )

    return {
        "raw_scores": raw_scores,
        "raw_row_count": raw_row_count,
        "valid_row_count": len(valid_df),
        "excluded_count": excluded_count,
        "stats_df": stats_df,
        "valid_df": valid_df,
    }


def cal(csv_file: str) -> dict:
    """คงฟังก์ชัน cal() เดิมไว้ เผื่อมีสคริปต์ภายนอกเรียกใช้งานโดยตรง"""
    return analyze_csv(csv_file)["raw_scores"]


def get_top5_priorities(valid_df: pd.DataFrame, stats_df: pd.DataFrame) -> pd.DataFrame:
    """จัดอันดับ 5 เรื่องที่ควรทำก่อน ตามความเสี่ยงและคะแนนของแต่ละหมวด"""
    gaps = valid_df[~valid_df["is_done"]].copy()
    if gaps.empty:
        return gaps

    def classify_priority(row):
        if row["is_missing_ev"]:
            return (
                1,
                "รอแนบหลักฐาน",
                "แนบหลักฐานประกอบทันที (ระบุสถานะ implemented แล้ว แต่ยังไม่มีหลักฐาน)",
            )
        if row["is_partial"]:
            return (
                2,
                "กำลังดำเนินการ",
                "เร่งปิดส่วนที่ค้างและรวบรวมหลักฐานให้ครบถ้วน",
            )
        return (
            3,
            "ยังไม่เริ่มดำเนินการ",
            "จัดทำนโยบาย/มาตรการควบคุมตามข้อกำหนดและเก็บหลักฐาน",
        )

    gaps[["priority_rank", "status_label", "action_plan"]] = gaps.apply(
        classify_priority, axis=1, result_type="expand"
    )

    theme_pct_map = dict(zip(stats_df["theme"], stats_df["pct"]))
    gaps["theme_pct"] = gaps["theme"].map(theme_pct_map)

    return gaps.sort_values(
        by=["priority_rank", "theme_pct", "control_id"],
        ascending=[True, True, True],
    ).head(5)


def generate_one_page_report(
    csv_path: str,
    analysis: dict,
    validated_report: percentage,
    output_prefix: str = "executive_summary",
) -> None:
    """สร้างรายงานสรุป 1 หน้า (PDF + PNG) พร้อมตัวเลขกระทบยอดและ Top 5 Action Items"""
    stats_df = analysis["stats_df"].copy()
    # ดึงค่าเปอร์เซ็นต์ที่ผ่านการตรวจสอบจาก Pydantic มาใช้โดยตรง เพื่อให้ตรงกับ JSON 100%
    validated_dict = validated_report.model_dump()
    stats_df["pct"] = stats_df["theme"].map(validated_dict)

    top5_df = get_top5_priorities(analysis["valid_df"], stats_df)

    total_valid = analysis["valid_row_count"]
    total_passed = int(stats_df["passed"].sum())
    overall_pct = round((total_passed / total_valid) * 100, 1) if total_valid > 0 else 0.0

    fig = plt.figure(figsize=(8.27, 11.69), facecolor="white")
    gs = fig.add_gridspec(
        nrows=4,
        ncols=1,
        height_ratios=[1.1, 2.7, 0.75, 3.6],
        hspace=0.35,
        left=0.08,
        right=0.92,
        top=0.94,
        bottom=0.05,
    )

    # ส่วนที่ 1: หัวรายงานและ KPI ภาพรวม
    ax_header = fig.add_subplot(gs[0])
    ax_header.axis("off")
    ax_header.text(
        0,
        0.82,
        "รายงานสรุปสถานะความพร้อม ISO/IEC 27001 (One-Page Summary)",
        fontsize=15,
        fontweight="bold",
        color="#1B365D",
    )
    ax_header.text(
        0,
        0.52,
        f"แหล่งข้อมูลดิบ: {csv_path}  |  ความพร้อมภาพรวม: {overall_pct:.1f}% ({total_passed}/{total_valid} ข้อ)",
        fontsize=10,
        color="#4A5568",
    )
    ax_header.plot([0, 1], [0.25, 0.25], color="#CBD5E0", linewidth=1.2, transform=ax_header.transAxes)

    # ส่วนที่ 2: กราฟแท่งแนวนอนพร้อมสัดส่วนจริงกำกับทุกแท่ง
    ax_chart = fig.add_subplot(gs[1])
    plot_df = stats_df.iloc[::-1]

    bars = ax_chart.barh(
        plot_df["theme"],
        plot_df["pct"],
        color="#2B6CB0",
        height=0.52,
        edgecolor="none",
    )

    bar_labels = [
        f" {row.pct:.1f}%  ({row.passed}/{row.total} ข้อ)"
        for row in plot_df.itertuples()
    ]
    ax_chart.bar_label(bars, labels=bar_labels, fontsize=9.5, fontweight="bold", color="#1A202C")

    ax_chart.set_xlim(0, 128)
    ax_chart.set_xlabel("ร้อยละความพร้อม (%)", fontsize=9.5, color="#2D3748")
    ax_chart.set_title(
        "1. ความคืบหน้าแยกตามหมวดหมู่ (ตัวเลขกำกับแสดงผลกระทบยอดกับข้อมูลดิบ)",
        loc="left",
        fontsize=11.5,
        fontweight="bold",
        color="#1B365D",
        pad=10,
    )
    ax_chart.spines["top"].set_visible(False)
    ax_chart.spines["right"].set_visible(False)
    ax_chart.grid(axis="x", linestyle="--", alpha=0.4)

    # ส่วนที่ 3: กล่องยืนยันการกระทบยอดข้อมูลดิบ
    ax_rec = fig.add_subplot(gs[2])
    ax_rec.axis("off")

    rec_box = patches.FancyBboxPatch(
        (0, 0.05),
        1,
        0.9,
        boxstyle="round,pad=0.02,rounding_size=0.03",
        facecolor="#F7FAFC",
        edgecolor="#CBD5E0",
        linewidth=1,
        transform=ax_rec.transAxes,
    )
    ax_rec.add_patch(rec_box)

    sum_passed = int(stats_df["passed"].sum())
    sum_missing = int(stats_df["missing_ev"].sum())
    sum_partial = int(stats_df["partial"].sum())
    sum_not = int(stats_df["not_started"].sum())

    rec_line1 = (
        f"ตารางกระทบยอดข้อมูลดิบ:  แถวทั้งหมดในไฟล์ {analysis['raw_row_count']} แถว  =  "
        f"รหัสตามมาตรฐาน {total_valid} แถว + ตัดออก (นอกขอบเขต) {analysis['excluded_count']} แถว"
    )
    rec_line2 = (
        f"จำแนกสถานะ ({total_valid} ข้อ):  ผ่านเกณฑ์สมบูรณ์ {sum_passed}  |  "
        f"รอแนบหลักฐาน {sum_missing}  |  กำลังดำเนินการ {sum_partial}  |  ยังไม่เริ่ม {sum_not}"
    )
    ax_rec.text(0.02, 0.65, rec_line1, fontsize=8.8, fontweight="bold", color="#2D3748", transform=ax_rec.transAxes)
    ax_rec.text(0.02, 0.25, rec_line2, fontsize=8.8, color="#4A5568", transform=ax_rec.transAxes)

    # ส่วนที่ 4: 5 เรื่องที่ควรทำก่อน (Top 5 Priority Action Items)
    ax_top5 = fig.add_subplot(gs[3])
    ax_top5.axis("off")
    ax_top5.text(
        0,
        0.96,
        "2. 5 เรื่องที่ควรทำก่อน (Top 5 Priority Action Items)",
        fontsize=11.5,
        fontweight="bold",
        color="#1B365D",
        transform=ax_top5.transAxes,
    )

    if top5_df.empty:
        ax_top5.text(
            0.02,
            0.80,
            "ผ่านเกณฑ์ครบถ้วนทุกรายการ ไม่มีรายการค้างดำเนินการ",
            fontsize=10,
            color="#2F855A",
            transform=ax_top5.transAxes,
        )
    else:
        y_pos = 0.78
        card_height = 0.155
        for idx, row in enumerate(top5_df.itertuples(), start=1):
            accent_color = (
                "#C53030"
                if row.priority_rank == 1
                else ("#D69E2E" if row.priority_rank == 2 else "#3182CE")
            )
            card = patches.FancyBboxPatch(
                (0, y_pos),
                1,
                card_height,
                boxstyle="round,pad=0.01,rounding_size=0.02",
                facecolor="#FFFFFF",
                edgecolor="#E2E8F0",
                linewidth=1,
                transform=ax_top5.transAxes,
            )
            ax_top5.add_patch(card)

            title_text = f"อันดับ {idx}  |  Control {row.control_id} ({row.theme})  —  สถานะ: {row.status_label}"
            ax_top5.text(
                0.02,
                y_pos + 0.095,
                title_text,
                fontsize=9.3,
                fontweight="bold",
                color=accent_color,
                transform=ax_top5.transAxes,
            )
            ax_top5.text(
                0.02,
                y_pos + 0.03,
                f"แนวทางดำเนินการ: {row.action_plan}",
                fontsize=8.8,
                color="#2D3748",
                transform=ax_top5.transAxes,
            )
            y_pos -= 0.185

    fig.savefig(f"{output_prefix}.pdf", dpi=300)
    fig.savefig(f"{output_prefix}.png", dpi=300)
    plt.close(fig)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="คำนวณ percent gap และสร้างรายงานสรุป 1 หน้า")
    parser.add_argument("csv_path", help="Path to csv")
    parser.add_argument(
        "-o",
        "--output",
        default="executive_summary",
        help="ชื่อไฟล์รายงานขาออก (ไม่ใส่นามสกุล ค่าเริ่มต้นคือ executive_summary)",
    )
    args = parser.parse_args()

    try:
        analysis = analyze_csv(args.csv_path)
        report = percentage.model_validate(analysis["raw_scores"])

        # 1. สร้างไฟล์รายงานสรุป 1 หน้า (executive_summary.pdf และ executive_summary.png)
        generate_one_page_report(args.csv_path, analysis, report, output_prefix=args.output)

        # 2. พิมพ์ JSON ออกทาง stdout เหมือนเดิม (ตัวตรวจอัตโนมัติอ่านผลตรงนี้)
        print(report.model_dump_json(ensure_ascii=False, indent=2))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        sys.exit(1)