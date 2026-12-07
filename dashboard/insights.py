from __future__ import annotations

import math
import re
from collections.abc import Iterable

import pandas as pd

VIETNAM_SOURCES = frozenset({"itviec", "topcv", "topdev"})
KAGGLE_SOURCE = "kaggle"
# The Kaggle dataset page itself says the data is synthetic and meant for practice.
KAGGLE_NOTE = (
    "Kaggle là bộ dữ liệu mô phỏng về việc làm AI và machine learning, được đăng lên "
    "để mọi người tập phân tích chứ không phải tin tuyển dụng thật."
)
LANGUAGE_SKILLS = frozenset({"english"})

MIN_SALARY_SAMPLE = 30  # fewer salary observations -> median is not comparable
SKEW_GAP = 0.30
FULL_COVERAGE = 0.995
NEAR_TIE = 1.05
FLAT_SALARY_GAP = 0.10
EVEN_DEMAND_RATIO = 1.6
RANK_MOVE = 4
COVERAGE_GAP = 0.15  # salary-coverage difference
MIN_COUNTRIES_FOR_SPREAD = 4
STALE_DAYS = 30
NON_PLACES = frozenset(
    {"remote", "anywhere", "worldwide", "global", "world", "anywhere in the world"}
)
REGION_LABELS = frozenset(
    {
        "emea",
        "apac",
        "latam",
        "mena",
        "eu",
        "europe",
        "asia",
        "africa",
        "americas",
        "north america",
        "south america",
    }
)
DE_SKILL_GAP = 0.10
PLACEHOLDER_LABELS = frozenset(
    {"", "unknown", "—", "nan", "none", "cần xem xét", "needs review", "n/a"}
)
MIN_COMPANIES_FOR_SOURCE_SHAPE = 30
CONCENTRATION_GAP = 0.05
MIN_LOCATIONS = 5
DISPERSION_GAP = 1.3
HOT_SALARY_RATIO = 2.0
MIN_TREND_BASE = 30
MIN_TREND_DROP = 0.90
MIXED_MARKET_GAP = 3.0
REMOTE_ONLY_SOURCES = frozenset({"weworkremotely", "remoteok"})

SOURCE_NOTES = {
    "itviec": "ITviec là nền tảng chuyên tin IT tại Việt Nam.",
    "topdev": "TopDev là nền tảng chuyên tin IT tại Việt Nam.",
    "topcv": "TopCV là nền tảng việc làm đa ngành, dashboard chỉ lấy các tin thuộc mảng IT.",
    "indeed": "Indeed gom tin từ nhiều nhà tuyển dụng, nên một công ty có thể xuất hiện dưới nhiều tên chi nhánh.",
    "weworkremotely": "WeWorkRemotely là bảng việc làm remote quốc tế.",
    "remoteok": "RemoteOK là bảng việc làm remote quốc tế.",
}


# --- helpers ------------------------------------------------------------


def usd(value) -> str:
    return "—" if pd.isna(value) else f"${value:,.0f}"


def pct(value, digits: int = 0) -> str:
    return "—" if pd.isna(value) else f"{value * 100:.{digits}f}%"


def scope_kind(sources: Iterable[str]) -> str:
    """Classify a source selection: empty / kaggle / single / vietnam / mixed."""
    names = {str(name).lower() for name in sources if pd.notna(name)}
    if not names:
        return "empty"
    if names == {KAGGLE_SOURCE}:
        return "kaggle"
    if len(names) == 1:
        return "single"
    if names <= VIETNAM_SOURCES:
        return "vietnam"
    return "mixed"


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " và " + names[-1]


def _is_language(name) -> bool:
    return str(name).lower() in LANGUAGE_SKILLS


def _is_non_place(label) -> bool:
    text = re.sub(r"\b(only|remote|based|region)\b", " ", str(label).lower())
    text = re.sub(r"[\s\-–,()/]+", " ", text).strip()
    return not text or text in NON_PLACES or text in REGION_LABELS


def _tied_names(values: pd.Series, target: float, digits: int = 2) -> list[str]:
    return [
        str(name)
        for name, value in values.items()
        if round(value, digits) == round(target, digits)
    ]


def _clean(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line and line.strip()]


def _median_range(rows: pd.DataFrame) -> str | None:
    usable = rows[
        rows["median_salary_usd"].notna()
        & (rows["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    if usable.empty:
        return None
    low, high = usable["median_salary_usd"].min(), usable["median_salary_usd"].max()
    if len(usable) == 1 or round(low) == round(high):
        return f"khoảng {usd(low)}/năm"
    return f"từ {usd(low)} đến {usd(high)}/năm tùy nguồn"


def _small_sample_note(rows: pd.DataFrame) -> str:
    small = rows[
        (rows["jobs_with_salary"] > 0) & (rows["jobs_with_salary"] < MIN_SALARY_SAMPLE)
    ]
    if small.empty:
        return ""
    total_column = "total_jobs" if "total_jobs" in small.columns else "job_count"
    parts = []
    for row in small.itertuples():
        if total_column in small.columns and pd.notna(getattr(row, total_column)):
            text = (
                f"{row.source_name} chỉ có {int(row.jobs_with_salary):,}/"  # type: ignore
                f"{int(getattr(row, total_column)):,} tin ghi lương"
            )
        else:
            text = (
                f"{row.source_name} chỉ có {int(row.jobs_with_salary):,} tin ghi lương"  # type: ignore
            )
        parts.append(text)
    return f"{_join(parts)}, chưa đủ {MIN_SALARY_SAMPLE} tin nên không được đưa vào so sánh median."


# --- Overview -----------------------------------------------------------


def overview_insights(
    kpis, country: pd.DataFrame, salary: pd.DataFrame, hot: pd.DataFrame
) -> list[str]:
    """kpis: row with total_jobs/jobs_with_salary. country: country,total_jobs.
    salary: per-source summary. hot: skill_name, job_count (30-day window)."""
    total = int(kpis.total_jobs)
    if not total or country.empty:
        return []
    lines: list[str] = []

    top = country.iloc[0]
    share = top.total_jobs / total
    if share >= 0.5:
        lines.append(
            f"{top.country} chiếm {share:.0%} số tin ({int(top.total_jobs):,}/{total:,}), "
            f"nên các con số tổng ở trang này nghiêng nhiều về {top.country}."
        )
    elif len(country) > 1:
        second = country.iloc[1]
        lines.append(
            f"{top.country} dẫn đầu với {int(top.total_jobs):,} tin ({share:.0%}), "
            f"tiếp theo là {second.country} ({int(second.total_jobs):,} tin)."
        )
    else:
        lines.append(f"Toàn bộ {total:,} tin đều thuộc {top.country}.")

    lines.append(_overview_country_coverage_line(country))

    by_source = salary.sort_values("total_jobs", ascending=False)
    if len(by_source) >= 2:
        a, b = by_source.iloc[0], by_source.iloc[1]
        lines.append(
            f"Về nguồn, {a.source_name} đóng góp {a.total_jobs / total:.0%} số tin "
            f"và {b.source_name} đóng góp {b.total_jobs / total:.0%}."
        )

    coverage = kpis.jobs_with_salary / total
    reliable = salary[
        salary["median_salary_usd"].notna()
        & (salary["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    salary_text = f"Có {coverage:.0%} tin ghi mức lương ({int(kpis.jobs_with_salary):,}/{total:,})."
    if len(reliable) >= 2:
        high = reliable.loc[reliable["median_salary_usd"].idxmax()]  # type: ignore
        low = reliable.loc[reliable["median_salary_usd"].idxmin()]  # type: ignore
        salary_text = (
            f"Median lương cao nhất ở {high.source_name} ({usd(high.median_salary_usd)}/năm), "
            f"thấp nhất ở {low.source_name} ({usd(low.median_salary_usd)}). "
            + salary_text
        )
    lines.append(salary_text)

    lines.append(_overview_skill_line(hot))
    lines.append(_overview_company_line(kpis, total))
    lines.append(_overview_country_spread_line(country, total))
    lines.append(_overview_source_coverage_line(salary))
    lines.append(_overview_freshness_line(kpis))
    lines.append(
        "Đây là dữ liệu crawl năm 2026, chỉ cho thấy bức tranh hiện tại, "
        "chưa nói được thị trường đang tăng hay giảm."
    )
    return _clean(lines)


def _overview_skill_top_line(hot: pd.DataFrame) -> str:
    if hot is None or hot.empty:
        return ""
    technical = hot[~hot["skill_name"].map(_is_language)].sort_values(
        "job_count", ascending=False, kind="stable"
    )
    if len(technical) < 3:
        return ""
    names = _join(
        [
            f"{row.skill_name} ({int(row.job_count):,})"  # type: ignore
            for row in technical.head(3).itertuples()
        ]
    )
    return f"Ba kỹ năng được yêu cầu nhiều nhất trong 30 ngày gần nhất: {names} tin."


def _overview_company_line(kpis, total: int) -> str:
    companies = getattr(kpis, "company_count", None)
    locations = getattr(kpis, "location_count", None)
    if companies is None or pd.isna(companies) or not companies:
        return ""
    text = f"Có {int(companies):,} công ty, trung bình {total / companies:.1f} tin mỗi công ty"
    if locations is not None and pd.notna(locations) and locations:
        text += f", trải trên {int(locations):,} địa điểm"
    return text + "."


def _overview_country_spread_line(country: pd.DataFrame, total: int) -> str:
    country = country[~country["country"].map(_is_non_place)]
    if len(country) < MIN_COUNTRIES_FOR_SPREAD or not total:
        return ""
    top3 = country.head(3)
    share = top3["total_jobs"].sum() / total
    if share >= FULL_COVERAGE:
        return ""
    return (
        f"Tin có mặt ở {len(country)} quốc gia; 3 nước đầu ({_join([str(n) for n in top3['country']])}) "
        f"chiếm {share:.0%}."
    )


def _overview_source_coverage_line(salary: pd.DataFrame) -> str:
    rows = salary[salary["total_jobs"] >= 10]
    if len(rows) < 2 or "jobs_with_salary" not in rows.columns:
        return ""
    rate = rows["jobs_with_salary"] / rows["total_jobs"]
    high, low = rate.idxmax(), rate.idxmin()
    if rate[high] - rate[low] < COVERAGE_GAP:  # type: ignore
        return ""
    return (
        f"Tỷ lệ tin ghi lương cao nhất ở {rows.loc[high, 'source_name']} ({rate[high]:.0%}), "  # type: ignore
        f"thấp nhất ở {rows.loc[low, 'source_name']} ({rate[low]:.0%}); số lương chung vì thế nghiêng về nguồn hay công khai lương."  # type: ignore
    )


def _overview_freshness_line(kpis) -> str:
    latest = pd.to_datetime(getattr(kpis, "latest_posted_date", None), errors="coerce")  # type: ignore
    crawled = pd.to_datetime(getattr(kpis, "last_crawled_at", None), errors="coerce")  # type: ignore
    if pd.isna(latest):
        return ""
    text = f"Tin có ngày đăng thật mới nhất là {latest:%d/%m/%Y}"
    if pd.notna(crawled):
        gap = (
            crawled.tz_localize(None) if crawled.tzinfo else crawled
        ).normalize() - latest.normalize()
        days = gap.days
        text += f", lần crawl gần nhất lúc {crawled:%d/%m/%Y}"
        if days > STALE_DAYS:
            text += f" (cách {days} ngày, dữ liệu có thể đã cũ)"
    return text + "."


def _overview_country_coverage_line(country: pd.DataFrame) -> str:
    if len(country) < 2 or "salary_coverage_rate" not in country.columns:
        return ""
    a, b = country.iloc[0], country.iloc[1]
    if min(a.total_jobs, b.total_jobs) < MIN_SALARY_SAMPLE:
        return ""
    if pd.isna(a.salary_coverage_rate) or pd.isna(b.salary_coverage_rate):
        return ""
    if abs(a.salary_coverage_rate - b.salary_coverage_rate) < COVERAGE_GAP:
        return ""
    return (
        f"Tỷ lệ tin ghi lương khác nhau khá nhiều giữa hai nước đứng đầu: "
        f"{a.country} {pct(a.salary_coverage_rate)}, {b.country} {pct(b.salary_coverage_rate)}. "
        "Nước ghi ít hơn thì mức lương của họ chỉ nói về nhóm tin chịu công khai."
    )


def _overview_skill_line(hot: pd.DataFrame) -> str:
    if hot is None or hot.empty:
        return ""
    ranked = hot.sort_values("job_count", ascending=False, kind="stable")
    technical = ranked[~ranked["skill_name"].map(_is_language)]
    if technical.empty:
        return ""
    top = technical.iloc[0]
    text = _overview_skill_top_line(hot) or (
        f"Trong 30 ngày gần nhất, {top.skill_name} được yêu cầu nhiều nhất ({int(top.job_count):,} tin)."
    )
    english = ranked[ranked["skill_name"].map(_is_language)]
    if not english.empty and english.iloc[0]["job_count"] > top.job_count:
        text += (
            f" Tiếng Anh còn nhiều hơn ({int(english.iloc[0]['job_count']):,} tin) "
            "nhưng là yêu cầu ngôn ngữ nên được tách riêng."
        )
    return text


# --- Job market ---------------------------------------------------------


def job_market_insights(filtered: pd.DataFrame) -> list[str]:
    """filtered: posted_date (datetime), source_name, country, job_count, posted_date_is_estimated."""
    if filtered.empty:
        return []
    lines: list[str] = []
    total = int(filtered["job_count"].sum())

    by_source = (
        filtered.groupby("source_name")["job_count"].sum().sort_values(ascending=False)
    )
    if len(by_source) > 1:
        lines.append(
            f"{by_source.index[0]} có nhiều tin nhất trong phạm vi đang chọn: "
            f"{int(by_source.iloc[0]):,}/{total:,} tin ({by_source.iloc[0] / total:.0%})."
        )
    else:
        lines.append(
            f"Phạm vi đang chọn chỉ có {by_source.index[0]} với {total:,} tin."
        )

    by_country = (
        filtered.groupby("country", dropna=False)["job_count"]
        .sum()
        .sort_values(ascending=False)
    )
    if not by_country.empty:
        top = by_country.iloc[0]
        text = f"{by_country.index[0]} dẫn đầu về quốc gia với {int(top):,} tin ({top / total:.0%})"
        if len(by_country) > 1 and top / by_country.iloc[1] < NEAR_TIE:
            text += f", sát nút với {by_country.index[1]}."
        elif len(by_country) > 1:
            text += (
                f", tiếp theo là {by_country.index[1]} ({int(by_country.iloc[1]):,})."
            )
        else:
            text += "."
        lines.append(text)

    lines.append(_country_spread_line(by_country, total))
    lines.append(_source_spread_line(by_source, total))
    lines.append(_country_top_line(by_country))
    lines.append(_overall_disclosure_line(filtered))
    lines.append(_source_country_line(filtered))
    lines.append(_source_disclosure_line(filtered))
    lines.append(_monthly_line(filtered))
    lines.append(_monthly_trend_line(filtered))
    lines.append(_weekday_line(filtered))
    lines.append(_busiest_day_line(filtered))
    lines.append(_date_coverage_line(filtered))
    lines.append(_undated_sources_line(filtered))
    return _clean(lines)


WEEKDAY_NAMES = [
    "thứ Hai",
    "thứ Ba",
    "thứ Tư",
    "thứ Năm",
    "thứ Sáu",
    "thứ Bảy",
    "Chủ nhật",
]
MIN_DAYS_FOR_WEEKDAY = 28
BUSY_DAY_RATIO = 3.0


def _dated_rows(filtered: pd.DataFrame) -> pd.DataFrame:
    dated = filtered[~filtered["posted_date_is_estimated"].astype(bool)]
    return dated[dated["posted_date"].notna()]


def _source_spread_line(by_source: pd.Series, total: int) -> str:
    if len(by_source) < 4 or not total:
        return ""
    top3 = by_source.head(3)
    share = top3.sum() / total
    if share >= FULL_COVERAGE:
        return ""
    return (
        f"3 nguồn đầu ({_join([str(n) for n in top3.index])}) cung cấp {share:.0%} số tin; "
        f"{len(by_source) - 3} nguồn còn lại chia nhau phần nhỏ hơn."
    )


def _country_top_line(by_country: pd.Series) -> str:
    named = by_country[
        by_country.index.notna() & ~by_country.index.to_series().map(_is_non_place)  # type: ignore
    ]
    if len(named) < 5:
        return ""
    return (
        "Năm quốc gia đầu: "
        + ", ".join(f"{name} ({int(count):,})" for name, count in named.head(5).items())
        + "."
    )


def _overall_disclosure_line(filtered: pd.DataFrame) -> str:
    if "salary_disclosure_rate" not in filtered.columns:
        return ""
    rows = filtered[filtered["salary_disclosure_rate"].notna()]
    total = rows["job_count"].sum()
    if not total:
        return ""
    rate = (rows["salary_disclosure_rate"] * rows["job_count"]).sum() / total
    return f"{rate:.0%} tin trong phạm vi đang chọn có ghi lương."


def _source_country_line(filtered: pd.DataFrame) -> str:
    by = filtered.groupby(["source_name", "country"])["job_count"].sum()
    parts = []
    for source in dict.fromkeys(by.index.get_level_values(0)):
        rows = by.loc[source]
        parts.append(
            (rows.sum(), f"{source}: {rows.idxmax()} {rows.max() / rows.sum():.0%}")
        )
    if len(parts) < 2:
        return ""
    parts.sort(key=lambda item: item[0], reverse=True)
    return (
        "Quốc gia chiếm nhiều nhất của từng nguồn: "
        + "; ".join(label for _, label in parts)
        + ". Cơ cấu quốc gia chung vì vậy chủ yếu phản ánh nguồn nào đang chiếm nhiều tin."
    )


def _source_disclosure_line(filtered: pd.DataFrame) -> str:
    if "salary_disclosure_rate" not in filtered.columns:
        return ""
    rows = filtered[filtered["salary_disclosure_rate"].notna()]
    if rows.empty:
        return ""
    grouped = (
        rows.assign(weighted=rows["salary_disclosure_rate"] * rows["job_count"])
        .groupby("source_name")[["weighted", "job_count"]]
        .sum()
    )
    grouped = grouped[grouped["job_count"] >= MIN_SALARY_SAMPLE]
    if len(grouped) < 2:
        return ""
    rate = grouped["weighted"] / grouped["job_count"]
    high, low = rate.idxmax(), rate.idxmin()
    if rate[high] - rate[low] < COVERAGE_GAP:  # type: ignore
        return ""
    return (
        f"Tỷ lệ tin ghi lương khác nhau rõ giữa các nguồn: cao nhất {high} ({rate[high]:.0%}), "  # type: ignore
        f"thấp nhất {low} ({rate[low]:.0%}). Số liệu lương ở các trang khác vì thế nghiêng về nguồn hay công khai lương."  # type: ignore
    )


def _monthly_trend_line(filtered: pd.DataFrame) -> str:
    dated = _dated_rows(filtered)
    if dated.empty:
        return ""
    monthly = (
        dated.assign(month=dated["posted_date"].dt.to_period("M"))
        .groupby("month")["job_count"]
        .sum()
    )
    first_day, last_day = dated["posted_date"].min(), dated["posted_date"].max()
    if last_day.day < last_day.days_in_month:
        monthly = monthly.iloc[:-1]
    if first_day.day > 7:
        monthly = monthly.iloc[1:]
    if len(monthly) < 3 or not monthly.iloc[0]:
        return ""
    start, end = monthly.iloc[0], monthly.iloc[-1]
    peak_month, peak = monthly.idxmax(), monthly.max()
    first_label = f"{monthly.index[0].month}/{monthly.index[0].year}"
    last_label = f"{monthly.index[-1].month}/{monthly.index[-1].year}"
    peak_label = f"{peak_month.month}/{peak_month.year}"  # type: ignore
    span = f"từ tháng {first_label} đến tháng {last_label}"
    if monthly.index[-1] != peak_month and end < peak * MIN_TREND_DROP:
        text = (
            f"Qua các tháng đầy đủ, {span}, số tin lên đỉnh ở tháng {peak_label} "
            f"({int(peak):,} tin) rồi giảm còn {int(end):,} tin ở tháng {last_label}."
        )
    elif start < MIN_TREND_BASE:
        text = (
            f"Qua các tháng đầy đủ, {span}, số tin tăng dần ({int(start):,} tin ở tháng {first_label}, "
            f"{int(end):,} tin ở tháng {last_label}). Tháng đầu còn quá ít tin nên không tính tỷ lệ tăng."
        )
    else:
        change = end / start - 1
        if abs(change) < 0.10:
            text = f"Giữa các tháng đầy đủ, {span}, số tin gần như đi ngang ({int(start):,} và {int(end):,} tin)."
        else:
            direction = "tăng" if change > 0 else "giảm"
            text = (
                f"Qua các tháng đầy đủ, {span}, số tin {direction} {abs(change):.0%} "
                f"({int(start):,} thành {int(end):,} tin)."
            )
    return (
        text
        + " Đây là số tin thu thập được, còn phụ thuộc lịch crawl nên chưa chắc phản ánh nhu cầu tuyển dụng thật."
    )


def _weekday_line(filtered: pd.DataFrame) -> str:
    dated = _dated_rows(filtered)
    if (
        dated.empty
        or dated["posted_date"].dt.normalize().nunique() < MIN_DAYS_FOR_WEEKDAY
    ):
        return ""
    by_day = dated.groupby(dated["posted_date"].dt.dayofweek)["job_count"].sum()
    total = by_day.sum()
    if not total:
        return ""
    top = int(by_day.idxmax())  # type: ignore
    weekend = by_day.reindex([5, 6]).fillna(0).sum() / total
    return (
        f"Theo thứ trong tuần, {WEEKDAY_NAMES[top]} có nhiều tin nhất ({by_day[top] / total:.0%}); "
        f"cuối tuần chỉ chiếm {weekend:.0%} (cả hai ngày cộng lại)."
    )


def _busiest_day_line(filtered: pd.DataFrame) -> str:
    dated = _dated_rows(filtered)
    if dated.empty:
        return ""
    daily = dated.groupby(dated["posted_date"].dt.normalize())["job_count"].sum()
    if len(daily) < 7 or not daily.median():
        return ""
    peak_day, peak = daily.idxmax(), daily.max()
    typical = daily.median()
    if peak >= BUSY_DAY_RATIO * typical:
        return (
            f"Ngày {peak_day:%d/%m/%Y} có {int(peak):,} tin, gấp {peak / typical:.1f} lần ngày thường "
            f"(median {typical:,.0f} tin/ngày); có thể do đăng hàng loạt hoặc một đợt crawl lớn nên không nên đọc là đợt tuyển mạnh."
        )
    return (
        f"Mỗi ngày có median {typical:,.0f} tin; ngày đông nhất ({peak_day:%d/%m/%Y}) có {int(peak):,} tin, "
        "không vượt xa ngày thường."
    )


def _date_coverage_line(filtered: pd.DataFrame) -> str:
    dated = _dated_rows(filtered)
    total = filtered["job_count"].sum()
    if dated.empty or not total:
        return ""
    count = dated["job_count"].sum()
    first, last = dated["posted_date"].min(), dated["posted_date"].max()
    days = (last - first).days + 1
    span = (
        f"từ {first:%d/%m/%Y} đến {last:%d/%m/%Y} ({days} ngày)"
        if days > 1
        else f"ngày {first:%d/%m/%Y}"
    )
    if count >= total * FULL_COVERAGE:
        return f"Tin nào cũng có ngày đăng thật, trải {span}."
    return (
        f"Chỉ {count / total:.0%} tin ({int(count):,}/{int(total):,}) có ngày đăng thật, trải {span}; "
        "biểu đồ theo tháng chỉ phản ánh phần này."
    )


def _country_spread_line(by_country: pd.Series, total: int) -> str:
    named = by_country[
        by_country.index.notna() & ~by_country.index.to_series().map(_is_non_place)  # type: ignore
    ]
    if len(named) < MIN_COUNTRIES_FOR_SPREAD or not total:
        return ""
    top3 = named.head(3)
    share = top3.sum() / total
    if share >= 0.995:
        return ""
    return (
        f"Tin trải ra {len(named)} quốc gia; 3 nước đầu ({_join([str(n) for n in top3.index])}) "
        f"chiếm {share:.0%}, phần còn lại chia nhỏ cho các nước khác."
    )


def _monthly_line(filtered: pd.DataFrame) -> str:
    dated = filtered[~filtered["posted_date_is_estimated"].astype(bool)]
    dated = dated[dated["posted_date"].notna()]
    if dated.empty:
        return ""
    monthly = (
        dated.assign(month=dated["posted_date"].dt.to_period("M"))
        .groupby("month")["job_count"]
        .sum()
    )
    if len(monthly) < 2:
        return ""
    peak = monthly.idxmax()
    last_day = dated["posted_date"].max()
    last_month = last_day.to_period("M")
    text = f"Tháng {peak.month}/{peak.year} có nhiều tin nhất ({int(monthly.max()):,})."  # type: ignore
    if last_month == monthly.index[-1] and last_day.day < last_day.days_in_month:
        text += (
            f" Tháng {last_month.month}/{last_month.year} mới có {int(monthly.iloc[-1]):,} tin "
            f"vì dữ liệu mới đến ngày {last_day.day}."
        )
    return text


def _undated_sources_line(filtered: pd.DataFrame) -> str:
    estimated = filtered.groupby("source_name")["posted_date_is_estimated"].apply(
        lambda s: bool(s.astype(bool).all())
    )
    names = list(estimated[estimated].index)
    if not names:
        return ""
    return (
        f"{_join(names)} không có ngày đăng thật nên không xuất hiện trong biểu đồ theo tháng, "
        "nhưng vẫn được tính ở các biểu đồ còn lại."
    )


# --- Vietnam vs international -------------------------------------------


def market_scope_insights(
    filtered: pd.DataFrame, context: pd.DataFrame | None = None
) -> list[str]:
    """Expected columns: market_year, source_name, market_scope, job_count,
    jobs_with_salary, median_salary_usd. `context` is the same frame before the
    year/source filters; it lets a narrow selection be put next to the rest."""
    if filtered.empty:
        return []
    kind = scope_kind(filtered["source_name"].unique())
    total = int(filtered["job_count"].sum())
    with_salary = int(filtered["jobs_with_salary"].sum())
    coverage = with_salary / total if total else 0.0
    years = sorted(filtered["market_year"].dropna().astype(int).unique())
    year = years[0] if len(years) == 1 else None
    scopes = sorted(filtered["market_scope"].dropna().unique())

    if kind == "kaggle":
        return _kaggle_scope_insights(
            filtered, year, total, with_salary, coverage, scopes, context
        )

    lines: list[str] = []
    if kind == "single":
        source = str(filtered["source_name"].iloc[0])
        lines.append(
            f"Riêng {source}: {total:,} tin. " + SOURCE_NOTES.get(source.lower(), "")
        )
    elif kind == "vietnam":
        by_source = filtered.groupby("source_name")["job_count"].sum().sort_values()
        lines.append(
            f"Riêng thị trường Việt Nam: {total:,} tin từ {len(by_source)} nguồn, "
            f"{by_source.index[-1]} chiếm {by_source.iloc[-1] / total:.0%}."
        )
    else:
        by_scope = filtered.groupby("market_scope")["job_count"].sum()
        lines.append(
            f"Trong {total:,} tin đang chọn, {by_scope.get('Vietnam', 0) / total:.0%} là tin Việt Nam "
            f"và {by_scope.get('International', 0) / total:.0%} là tin quốc tế."
        )
    lines.append(_scope_salary_line(filtered, kind, coverage))
    if kind == "mixed":
        lines.append(_scope_coverage_line(filtered))
    lines.append(_small_sample_note(filtered))
    if kind == "single":
        lines.append(_mean_median_line(filtered))
    if kind in ("mixed", "vietnam"):
        lines.append(_source_structure_line(filtered))
    if kind == "mixed":
        lines.append(_scope_lead_line(filtered))
        lines.append(_scope_salary_share_line(filtered))
    if kind in ("mixed", "vietnam"):
        lines.append(_source_median_extremes_line(filtered))
        lines.append(_low_disclosure_line(filtered))
    if kind == "single":
        lines.append(_single_scope_split_line(filtered))
    lines.append(_year_split_line(filtered))
    if kind in ("single", "vietnam"):
        lines.append(_context_share_line(filtered, context, kaggle=False))
        lines.append(_context_salary_line(filtered, context, kaggle=False))
    return _clean(lines)


def _central_median(rows: pd.DataFrame) -> float | None:
    usable = rows[
        rows["median_salary_usd"].notna()
        & (rows["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    return None if usable.empty else float(usable["median_salary_usd"].median())


def _context_share_line(
    filtered: pd.DataFrame, context: pd.DataFrame | None, *, kaggle: bool
) -> str:
    if context is None or context.empty:
        return ""
    is_kaggle = context["source_name"].astype(str).str.lower() == KAGGLE_SOURCE
    if kaggle:
        pool = context[is_kaggle]
        label = "toàn bộ dữ liệu Kaggle"
    else:
        years = filtered["market_year"].dropna().unique()
        pool = context[~is_kaggle & context["market_year"].isin(years)]
        label = "toàn bộ tin crawl cùng năm"
    total = pool["job_count"].sum()
    if not total:
        return ""
    mine = filtered["job_count"].sum()
    share = mine / total
    if share >= FULL_COVERAGE:
        return ""
    return f"Phạm vi đang chọn chiếm {share:.0%} của {label} ({int(mine):,}/{int(total):,} tin)."


def _context_salary_line(
    filtered: pd.DataFrame, context: pd.DataFrame | None, *, kaggle: bool
) -> str:
    if context is None or context.empty:
        return ""
    mine = _central_median(filtered)
    if mine is None:
        return ""
    selected = set(filtered["source_name"].astype(str).str.lower())
    names = context["source_name"].astype(str).str.lower()
    if kaggle:
        return ""
    years = filtered["market_year"].dropna().unique()
    ref = context[
        ~names.isin(selected)
        & (names != KAGGLE_SOURCE)
        & context["market_year"].isin(years)
    ]
    label = "các nguồn còn lại cùng năm"
    other = _central_median(ref)
    if other is None or not other:
        return ""
    ratio = mine / other
    if 0.9 <= ratio <= 1.1:
        rel = "xấp xỉ"
    elif ratio > 1:
        rel = f"cao gấp khoảng {ratio:.1f} lần"
    else:
        rel = f"bằng khoảng {ratio:.1f} lần"
    text = f"Median lương của phạm vi đang chọn ({usd(mine)}/năm) {rel} {label} ({usd(other)}/năm; trung vị của median các nguồn)."
    return text


LOW_DISCLOSURE = 0.10


def _source_totals(filtered: pd.DataFrame) -> pd.DataFrame:
    return (
        filtered.groupby("source_name")[["job_count", "jobs_with_salary"]]
        .sum()
        .sort_values("job_count", ascending=False)
    )


def _source_structure_line(filtered: pd.DataFrame) -> str:
    totals = _source_totals(filtered)
    total = totals["job_count"].sum()
    if len(totals) < 2 or not total:
        return ""
    parts = [
        f"{name} {count / total:.0%}"
        for name, count in totals["job_count"].head(4).items()
    ]
    rest = len(totals) - 4
    return (
        "Cơ cấu nguồn: "
        + ", ".join(parts)
        + (f", cùng {rest} nguồn nhỏ hơn." if rest > 0 else ".")
    )


def _scope_lead_line(filtered: pd.DataFrame) -> str:
    parts = []
    for scope, label in (("Vietnam", "Việt Nam"), ("International", "quốc tế")):
        rows = filtered[filtered["market_scope"] == scope]
        by_source = (
            rows.groupby("source_name")["job_count"].sum().sort_values(ascending=False)
        )
        if by_source.empty:
            return ""
        parts.append(
            f"phía {label} có {len(by_source)} nguồn, {by_source.index[0]} chiếm {by_source.iloc[0] / by_source.sum():.0%}"
        )
    return _cap(_join(parts)) + "."


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _scope_salary_share_line(filtered: pd.DataFrame) -> str:
    by_scope = filtered.groupby("market_scope")[["job_count", "jobs_with_salary"]].sum()
    if "Vietnam" not in by_scope.index or by_scope["jobs_with_salary"].sum() <= 0:
        return ""
    jobs_share = by_scope.loc["Vietnam", "job_count"] / by_scope["job_count"].sum()  # type: ignore
    salary_share = (
        by_scope.loc["Vietnam", "jobs_with_salary"] / by_scope["jobs_with_salary"].sum()
    )  # type: ignore
    if abs(jobs_share - salary_share) < 0.10:  # type: ignore
        return ""
    return (
        f"Tin Việt Nam chiếm {jobs_share:.0%} tổng số tin nhưng chỉ {salary_share:.0%} số tin có ghi lương; "
        "số liệu lương vì vậy nói nhiều hơn về phía còn lại."
        if salary_share < jobs_share  # type: ignore
        else f"Tin Việt Nam chiếm {jobs_share:.0%} tổng số tin nhưng tới {salary_share:.0%} số tin có ghi lương."
    )


def _source_median_extremes_line(filtered: pd.DataFrame) -> str:
    usable = filtered[
        filtered["median_salary_usd"].notna()
        & (filtered["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    per_source = usable.groupby("source_name")["median_salary_usd"].median()
    if len(per_source) < 2:
        return ""
    high, low = per_source.idxmax(), per_source.idxmin()
    if round(per_source[high]) == round(per_source[low]):  # type: ignore
        return ""
    return (
        f"Median lương cao nhất ở {high} ({usd(per_source[high])}/năm), thấp nhất ở {low} ({usd(per_source[low])}/năm), "  # type: ignore
        f"chênh khoảng {per_source[high] / per_source[low]:.1f} lần; mỗi nguồn có mặt bằng vị trí và cấp bậc khác nhau."  # type: ignore
    )


def _low_disclosure_line(filtered: pd.DataFrame) -> str:
    totals = _source_totals(filtered)
    totals = totals[totals["job_count"] >= MIN_SALARY_SAMPLE]
    rate = totals["jobs_with_salary"] / totals["job_count"]
    names = [str(name) for name in rate[rate < LOW_DISCLOSURE].index]
    if not names:
        return ""
    return f"{_join(names)} ghi lương ở dưới {LOW_DISCLOSURE:.0%} số tin, nên gần như không góp vào các con số lương."


def _single_scope_split_line(filtered: pd.DataFrame) -> str:
    by_scope = (
        filtered.groupby("market_scope")["job_count"].sum().sort_values(ascending=False)
    )
    total = by_scope.sum()
    if by_scope.empty or not total:
        return ""
    if len(by_scope) == 1:
        label = "Việt Nam" if by_scope.index[0] == "Vietnam" else "quốc tế"
        return f"Toàn bộ tin của nguồn này được xếp vào nhóm {label}."
    return (
        "Trong nguồn này, "
        + _join(
            [
                f"{name} {pc}%"
                for name, pc in zip(by_scope.index, _whole_percents(by_scope / total))
            ]
        )
        + " số tin."
    )


def _mean_median_line(filtered: pd.DataFrame) -> str:
    if "avg_salary_usd" not in filtered.columns:
        return ""
    rows = filtered[
        filtered["median_salary_usd"].notna()
        & filtered["avg_salary_usd"].notna()
        & (filtered["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    if len(rows) != 1 or not rows.iloc[0]["median_salary_usd"]:
        return ""
    mean, median = rows.iloc[0]["avg_salary_usd"], rows.iloc[0]["median_salary_usd"]
    gap = (mean - median) / median
    if abs(gap) < 0.05:
        return f"Mean ({usd(mean)}) và median ({usd(median)}) gần như trùng nhau, nên ít có nhóm lương cực đoan kéo lệch."
    side = "cao" if gap > 0 else "thấp"
    text = f"Mean ({usd(mean)}) {side} hơn median ({usd(median)}) khoảng {abs(gap):.0%}"
    return text + (
        ", tức là có một nhóm tin lương cao kéo mean lên; median là con số sát hơn."
        if gap >= SKEW_GAP
        else ", mức chênh vừa phải."
    )


def _year_split_line(filtered: pd.DataFrame) -> str:
    by_year = filtered.groupby("market_year")[["job_count", "jobs_with_salary"]].sum()
    if len(by_year) < 2:
        return ""
    parts = [
        f"{int(year)}: {int(row.job_count):,} tin"  # type: ignore
        for year, row in by_year.iterrows()  # type: ignore
    ]
    medians = {}
    for year, rows in filtered.groupby("market_year"):
        usable = rows[
            rows["median_salary_usd"].notna()
            & (rows["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
        ]
        if not usable.empty:
            medians[int(year)] = usable["median_salary_usd"].median()  # type: ignore
    text = "Theo năm, " + "; ".join(parts) + "."
    if len(medians) >= 2:
        text += (
            " Median lương: "
            + ", ".join(f"{y} {usd(v)}" for y, v in medians.items())
            + "."
        )
    return (
        text
        + " Các năm khác nhau về độ dài dữ liệu và nguồn nên đây là so sánh bộ dữ liệu, không phải xu hướng."
    )


def _scope_salary_line(filtered: pd.DataFrame, kind: str, coverage: float) -> str:
    if kind == "mixed":
        per_scope = {
            scope: _median_range(rows)
            for scope, rows in filtered.groupby("market_scope")
        }
        vn, intl = per_scope.get("Vietnam"), per_scope.get("International")
        if vn and intl:
            return (
                f"Median lương của các nguồn Việt Nam là {vn}, nguồn quốc tế là {intl}. "
                "Chưa tách theo cấp bậc và vị trí nên chỉ so được mặt bằng chung."
            )
    median_text = _median_range(filtered)
    if median_text:
        return f"{pct(coverage)} tin có ghi lương, median {median_text} (chỉ tính các tin có ghi lương)."
    return f"Chỉ {pct(coverage)} tin ghi lương nên chưa đủ để tính median."


def _scope_coverage_line(filtered: pd.DataFrame) -> str:
    by_scope = filtered.groupby("market_scope")[["job_count", "jobs_with_salary"]].sum()
    if not {"Vietnam", "International"} <= set(by_scope.index):
        return ""
    rates = (by_scope["jobs_with_salary"] / by_scope["job_count"]).to_dict()
    if abs(rates["Vietnam"] - rates["International"]) < COVERAGE_GAP:
        return ""
    return (
        f"Tỷ lệ tin ghi lương: Việt Nam {pct(rates['Vietnam'])}, quốc tế {pct(rates['International'])}. "
        "Bên nào ghi ít hơn thì median của bên đó chỉ nói về nhóm tin chịu công khai lương."
    )


def _kaggle_scope_insights(
    filtered: pd.DataFrame,
    year: int | None,
    total: int,
    with_salary: int,
    coverage: float,
    scopes: list[str],
    context: pd.DataFrame | None = None,
) -> list[str]:
    label = f"Kaggle {year}" if year else "Kaggle"
    scope_text = (
        "toàn bộ là tin quốc tế, không có tin Việt Nam"
        if scopes == ["International"]
        else f"gồm nhóm {_join(scopes)}"
    )
    first = f"{label} có {total:,} tin, {scope_text}."
    if year == 2025:
        first += " Dữ liệu chỉ chạy đến tháng 4/2025."
    lines = [first]
    median_text = _median_range(filtered)
    if coverage >= FULL_COVERAGE and median_text:
        lines.append(
            f"Tin nào cũng ghi lương ({with_salary:,}/{total:,}), median {median_text}."
        )
    elif median_text:
        lines.append(f"{pct(coverage)} tin ghi lương, median {median_text}.")
    lines.append(f"{KAGGLE_NOTE} Muốn xem thị trường thực, chọn năm 2026.")
    lines.append(_year_split_line(filtered))
    lines.append(_mean_median_line(filtered))
    lines.append(_context_share_line(filtered, context, kaggle=True))
    return _clean(lines)


# --- Companies ----------------------------------------------------------


def company_insights(
    filtered: pd.DataFrame,
    source: str,
    *,
    agency_pattern: str | None = None,
    hide_agency: bool = True,
) -> list[str]:
    """`source` is 'All' or one source name. Columns: company_group_key,
    company_name, source_name, job_count, jobs_with_salary."""
    if filtered.empty:
        return []
    note = ", tính trên số tin đang hiển thị" if hide_agency and agency_pattern else ""
    lines = (
        _company_all_sources(filtered, note)
        if source == "All"
        else _company_single_source(filtered, source, note)
    )
    if not hide_agency and agency_pattern and lines:
        leader = _leader_name(filtered, source)
        if leader and re.search(agency_pattern, leader, flags=re.IGNORECASE):
            lines.append(
                f"{leader} trông giống đơn vị tuyển hộ (agency) hơn là công ty tự tuyển. "
                "Bật lại ô ẩn agency nếu chỉ muốn xem công ty tuyển cho chính mình."
            )
    return _clean(lines)


def _leader_name(filtered: pd.DataFrame, source: str) -> str | None:
    if source == "All":
        totals = filtered.groupby("company_group_key")["job_count"].sum()
        rows = filtered[filtered["company_group_key"] == totals.idxmax()]
        return str(
            rows.sort_values("job_count", ascending=False).iloc[0]["company_name"]
        )
    return str(filtered.loc[filtered["job_count"].idxmax(), "company_name"])  # type: ignore


def _company_all_sources(filtered: pd.DataFrame, note: str = "") -> list[str]:
    totals = (
        filtered.groupby("company_group_key")
        .agg(job_count=("job_count", "sum"), source_count=("source_name", "nunique"))
        .sort_values("job_count", ascending=False)
    )
    total_jobs = int(totals["job_count"].sum())
    leader = _leader_name(filtered, "All")
    top = totals.iloc[0]
    lines = [
        f"{leader} tuyển nhiều nhất với {int(top.job_count):,} tin ({top.job_count / total_jobs:.1%} tổng số tin{note})"
        + (f", gộp từ {int(top.source_count)} nguồn." if top.source_count > 1 else ".")
    ]
    multi = int((totals["source_count"] > 1).sum())
    if multi:
        lines.append(
            f"{multi:,} công ty ({multi / len(totals):.0%}) xuất hiện ở từ 2 nguồn trở lên. "
            "Có thể cùng một vị trí được đăng lại ở nhiều nơi, nên số tin của họ bị tính trùng."
        )
    leaders = (
        filtered.sort_values("job_count", ascending=False)
        .drop_duplicates("source_name")
        .sort_values("job_count", ascending=False)
    )
    if len(leaders) > 1:
        parts = [
            f"{row.source_name} – {row.company_name} ({int(row.job_count):,})"  # type: ignore
            for row in leaders.itertuples()
        ]
        lines.append(
            "Đứng đầu từng nguồn: "
            + "; ".join(parts)
            + ". Chọn một nguồn ở bộ lọc để xem sâu hơn."
        )
    lines.append(_company_concentration_line(totals, note))
    lines.append(_company_source_shape_line(filtered))
    lines.append(_company_all_industry_line(filtered))
    lines.append(_company_locations_line(filtered))
    return lines


def _company_concentration_line(totals: pd.DataFrame, note: str = "") -> str:
    total_jobs = totals["job_count"].sum()
    if len(totals) < 20 or not total_jobs:
        return ""
    top10 = totals.head(10)["job_count"].sum() / total_jobs
    singles = (totals["job_count"] == 1).mean()
    return (
        f"10 công ty đầu chiếm {top10:.0%} tổng số tin{note}. Trong {len(totals):,} công ty "
        f"(đã gộp theo tên), {singles:.0%} chỉ đăng đúng 1 tin."
    )


def _company_source_shape_line(filtered: pd.DataFrame) -> str:
    """Which source is dominated by a few names and which is spread out."""
    shapes = []
    for source, rows in filtered.groupby("source_name"):
        if len(rows) < MIN_COMPANIES_FOR_SOURCE_SHAPE:
            continue
        ranked = rows.sort_values("job_count", ascending=False)
        shapes.append(
            (str(source), ranked.head(5)["job_count"].sum() / ranked["job_count"].sum())
        )
    if len(shapes) < 2:
        return ""
    high = max(shapes, key=lambda item: item[1])
    low = min(shapes, key=lambda item: item[1])
    if high[1] - low[1] < CONCENTRATION_GAP:
        return ""
    return (
        f"{high[0]} tập trung nhất: 5 công ty đầu chiếm {high[1]:.0%} tin của nguồn. "
        f"{low[0]} phân tán nhất, 5 công ty đầu chỉ chiếm {low[1]:.0%}."
    )


def _company_all_industry_line(filtered: pd.DataFrame) -> str:
    labelled = _labelled(filtered, "industry")
    if labelled.empty:
        return ""
    rows = filtered.loc[labelled.index].assign(industry=labelled)
    jobs = rows.groupby("industry")["job_count"].sum().sort_values(ascending=False)
    total = filtered["job_count"].sum()
    if rows["job_count"].sum() / total < 0.3:
        return ""
    text = (
        f"Trong các tin có ghi ngành ({rows['job_count'].sum() / total:.0%} tổng số tin), "
        f"{jobs.index[0]} chiếm {jobs.iloc[0] / rows['job_count'].sum():.0%}."
    )
    if rows["source_name"].nunique() > 1:
        text += " Tên ngành do mỗi nguồn tự đặt nên có thể trùng nghĩa nhưng khác tên."
    return text


def _company_locations_line(filtered: pd.DataFrame) -> str:
    if "active_location_count" not in filtered.columns:
        return ""
    ranked = filtered.sort_values("active_location_count", ascending=False)
    top = ranked.iloc[0]
    if top.active_location_count < MIN_LOCATIONS:
        return ""
    if (
        len(ranked) > 1
        and ranked.iloc[1].active_location_count == top.active_location_count
    ):
        return ""
    return (
        f"{top.company_name} ({top.source_name}) đang tuyển ở {int(top.active_location_count)} "
        "địa điểm khác nhau, nhiều nhất trong bảng."
    )


def _company_single_source(
    filtered: pd.DataFrame, source: str, note: str = ""
) -> list[str]:
    ranked = filtered.sort_values("job_count", ascending=False).reset_index(drop=True)
    total_jobs = int(ranked["job_count"].sum())
    first = ranked.iloc[0]
    lead = (
        f"{first.company_name} dẫn đầu ở {source} với {int(first.job_count):,} tin "
        f"({first.job_count / total_jobs:.1%} số tin của nguồn{note})"
    )
    if len(ranked) > 1:
        second = ranked.iloc[1]
        ratio = first.job_count / second.job_count if second.job_count else None
        rest = ranked.iloc[1:]
        runners = rest[rest["job_count"] == second.job_count]["company_name"]
        runner_text = _join([str(name) for name in runners.head(2)])
        if len(runners) > 2:
            runner_text += f" và {len(runners) - 2} công ty khác"
        if ratio and ratio >= 1.5:
            lead += f", gấp {ratio:.1f} lần {second.company_name} ở vị trí thứ hai."
        elif ratio and ratio < NEAR_TIE:
            lead += f", ngang với {runner_text} ({int(second.job_count):,} tin)."
        else:
            lead += f", nhỉnh hơn {runner_text} ({int(second.job_count):,} tin)."
    else:
        lead += "."
    lines = [lead]

    top5_share = ranked.head(5)["job_count"].sum() / total_jobs
    if top5_share >= 0.35:
        shape = " Tin tập trung vào vài tên lớn."
    elif top5_share < 0.15:
        shape = " Tin khá phân tán, không công ty nào áp đảo."
    else:
        shape = ""
    singles = (ranked["job_count"] == 1).mean()
    lines.append(
        f"5 công ty đầu chiếm {top5_share:.0%} số tin của {source}{note}.{shape} "
        f"Trong {len(ranked):,} công ty, {singles:.0%} chỉ đăng đúng 1 tin."
    )
    if first.job_count >= 5:
        lines.append(
            f"{first.company_name} có {int(first.jobs_with_salary):,}/{int(first.job_count):,} tin ghi lương."
        )
    top20 = ranked.head(20)
    lines.append(_company_industry_line(top20))
    lines.append(_company_size_line(top20))
    lines.append(_company_inactive_line(top20, filtered))
    lines.append(SOURCE_NOTES.get(source.lower(), ""))
    return lines


def _labelled(top: pd.DataFrame, column: str) -> pd.Series:
    if column not in top.columns:
        return pd.Series(dtype=str)
    values = top[column].dropna().astype(str).str.strip()
    return values[~values.str.lower().isin(sorted(PLACEHOLDER_LABELS))]


def _company_industry_line(top: pd.DataFrame) -> str:
    values = _labelled(top, "industry")
    if len(values) < 10:
        return ""
    counts = values.value_counts()
    if counts.iloc[0] < 3:
        return ""
    if counts.iloc[0] == len(values):
        return f"Cả {len(values)} công ty đầu bảng có ghi ngành đều thuộc {counts.index[0]}."
    return (
        f"Trong {len(values)} công ty đầu bảng có ghi ngành, {counts.index[0]} nhiều nhất "
        f"({int(counts.iloc[0])} công ty)."
    )


def _company_size_line(top: pd.DataFrame) -> str:
    values = _labelled(top, "company_size")
    if len(values) < 10:
        return ""
    counts = values.value_counts()
    if counts.iloc[0] / len(values) < 0.4:
        return ""
    return (
        f'Về quy mô, nhóm "{counts.index[0]}" chiếm {counts.iloc[0] / len(values):.0%} '
        f"trong {len(values)} công ty đầu bảng có ghi quy mô."
    )


def _company_inactive_line(top: pd.DataFrame, filtered: pd.DataFrame) -> str:
    if "latest_posted_date" not in top.columns:
        return ""
    reference = pd.to_datetime(filtered["latest_posted_date"], errors="coerce").max()
    dates = pd.to_datetime(top["latest_posted_date"], errors="coerce")
    if pd.isna(reference) or dates.notna().sum() < 10:
        return ""
    stale = int((dates < reference - pd.Timedelta(days=STALE_DAYS)).sum())
    if not stale:
        return ""
    since = "từ đầu dữ liệu"
    if "first_posted_date" in filtered.columns:
        first = pd.to_datetime(filtered["first_posted_date"], errors="coerce").min()
        if pd.notna(first):
            since = f"từ {first:%d/%m/%Y}"
    return (
        f"{stale}/{int(dates.notna().sum())} công ty đầu bảng không có tin mới nào trong "
        f"{STALE_DAYS} ngày trước ngày đăng gần nhất của nguồn ({reference:%d/%m/%Y}). "
        f"Số tin của họ là lượng đã đăng {since}, chưa chắc còn đang tuyển."
    )


# --- Salary page --------------------------------------------------------


def salary_insights(
    summary: pd.DataFrame, detail: pd.DataFrame | None = None
) -> list[str]:
    """summary: per-source (total_jobs, jobs_with_salary, salary_coverage_rate,
    avg_salary_usd, median_salary_usd). detail: per-job salary_mid_usd."""
    usable = summary[
        summary["median_salary_usd"].notna() & (summary["jobs_with_salary"] > 0)
    ]
    reliable = usable[usable["jobs_with_salary"] >= MIN_SALARY_SAMPLE]
    lines: list[str] = []

    if len(reliable) >= 2:
        high = reliable.loc[reliable["median_salary_usd"].idxmax()]  # type: ignore
        low = reliable.loc[reliable["median_salary_usd"].idxmin()]  # type: ignore
        ratio = (
            high.median_salary_usd / low.median_salary_usd
            if low.median_salary_usd
            else None
        )
        text = (
            f"Theo median, {high.source_name} cao nhất ({usd(high.median_salary_usd)}/năm) "
            f"và {low.source_name} thấp nhất ({usd(low.median_salary_usd)}/năm)"
        )
        text += (
            f", chênh nhau khoảng {ratio:.1f} lần." if ratio and ratio >= 1.5 else "."
        )
        if (
            str(low.source_name).lower() in VIETNAM_SOURCES
            and str(high.source_name).lower() not in VIETNAM_SOURCES
        ):
            text += " Khoảng cách này có thể là do so tin quốc tế với tin Việt Nam."
        lines.append(text)
    elif len(reliable) == 1:
        only = reliable.iloc[0]
        lines.append(
            f"Chỉ {only.source_name} có đủ tin ghi lương để tính median: {usd(only.median_salary_usd)}/năm."
        )

    lines.append(_salary_spread_line(reliable, detail))
    lines.append(_salary_dispersion_line(reliable, detail))
    lines.append(_salary_coverage_line(summary))

    skewed = reliable[reliable["median_salary_usd"] > 0].assign(
        gap=lambda frame: (
            (frame["avg_salary_usd"] - frame["median_salary_usd"])
            / frame["median_salary_usd"]
        )
    )
    skewed = skewed[skewed["gap"].abs() >= SKEW_GAP].sort_values(
        "gap", key=lambda s: s.abs(), ascending=False
    )
    for row in skewed.head(2).itertuples():
        if row.gap > 0:  # type: ignore
            lines.append(_skew_high_line(row, _market_split(detail, row.source_name)))
        else:
            lines.append(
                f"Ở {row.source_name}, mean ({usd(row.avg_salary_usd)}) thấp hơn median "
                f"({usd(row.median_salary_usd)}) {abs(row.gap):.0%}: một số mức lương rất thấp kéo mean xuống."  # type: ignore
            )
    lines.append(_small_sample_note(usable))
    lines.append(_salary_ranking_line(reliable))
    lines.append(_salary_sample_line(summary, reliable))
    return _clean(lines)


def _market_split(
    detail: pd.DataFrame | None, source
) -> tuple[float, int, float, int] | None:
    """(Vietnam median, n, other median, n) when one source holds both markets."""
    if detail is None or detail.empty or "country" not in detail.columns:
        return None
    rows = detail[detail["source_name"] == source].dropna(subset=["salary_mid_usd"])
    is_vn = rows["country"].astype(str).str.lower() == "vietnam"
    vn, other = rows.loc[is_vn, "salary_mid_usd"], rows.loc[~is_vn, "salary_mid_usd"]
    if len(vn) < MIN_SALARY_SAMPLE or len(other) < MIN_SALARY_SAMPLE:
        return None
    return float(vn.median()), len(vn), float(other.median()), len(other)


def _skew_high_line(row, split) -> str:
    base = (
        f"Ở {row.source_name}, mean ({usd(row.avg_salary_usd)}) cao hơn median "
        f"({usd(row.median_salary_usd)}) tới {row.gap:.0%}"
    )
    if split and split[0] and split[2] / split[0] >= MIXED_MARKET_GAP:
        vn_median, vn_n, other_median, other_n = split
        return (
            f"{base}: nguồn này gộp tin Việt Nam (median {usd(vn_median)}, {vn_n:,} tin) với tin quốc tế "
            f"(median {usd(other_median)}, {other_n:,} tin), nên mean và median đều nằm giữa hai nhóm. "
            "Đọc riêng từng thị trường sẽ đúng hơn."
        )
    return f"{base}: vài mức lương rất cao kéo mean lên, nên median sát thực tế hơn."


def _salary_ranking_line(reliable: pd.DataFrame) -> str:
    if len(reliable) < 3:
        return ""
    ordered = reliable.sort_values("median_salary_usd", ascending=False)
    return (
        "Xếp theo median lương: "
        + ", ".join(
            f"{row.source_name} {usd(row.median_salary_usd)}"
            for row in ordered.itertuples()
        )
        + "."
    )


def _salary_sample_line(summary: pd.DataFrame, reliable: pd.DataFrame) -> str:
    with_salary = summary[summary["jobs_with_salary"] > 0]
    if with_salary.empty:
        return ""
    return (
        f"{len(reliable)}/{len(with_salary)} nguồn có ghi lương đủ {MIN_SALARY_SAMPLE} tin để tính median; "
        f"tổng cộng {int(with_salary['jobs_with_salary'].sum()):,} tin có lương."
    )


def _salary_spread_line(reliable: pd.DataFrame, detail: pd.DataFrame | None) -> str:
    """Where the middle half of salaries sits for the source with most data."""
    if detail is None or detail.empty or reliable.empty:
        return ""
    biggest = reliable.loc[reliable["jobs_with_salary"].idxmax(), "source_name"]  # type: ignore
    values = detail.loc[detail["source_name"] == biggest, "salary_mid_usd"].dropna()
    if len(values) < MIN_SALARY_SAMPLE:
        return ""
    q1, med, q3 = values.quantile([0.25, 0.5, 0.75])
    return (
        f"{biggest} có nhiều tin ghi lương nhất ({len(values):,} tin): một nửa số tin nằm trong khoảng "
        f"{usd(q1)}–{usd(q3)}/năm, median {usd(med)}."
    )


def _salary_dispersion_line(reliable: pd.DataFrame, detail: pd.DataFrame | None) -> str:
    """Which source has the widest / narrowest spread between Q1 and Q3."""
    if detail is None or detail.empty or len(reliable) < 2:
        return ""
    rows = []
    for source in reliable["source_name"]:
        values = detail.loc[detail["source_name"] == source, "salary_mid_usd"].dropna()
        if len(values) < MIN_SALARY_SAMPLE:
            continue
        q1, q3 = values.quantile([0.25, 0.75])
        if q1 > 0:
            rows.append((str(source), q1, q3, q3 / q1))
    if len(rows) < 2:
        return ""
    wide = max(rows, key=lambda r: r[3])
    narrow = min(rows, key=lambda r: r[3])
    if wide[3] / narrow[3] < DISPERSION_GAP:
        return ""
    return (
        f"Mức lương ở {wide[0]} trải rộng nhất: nhóm lương cao (một phần tư trên cùng) bắt đầu từ {usd(wide[2])}, "
        f"gấp {wide[3]:.1f} lần ngưỡng của nhóm lương thấp ({usd(wide[1])}). "
        f"{narrow[0]} đồng đều hơn, chỉ gấp {narrow[3]:.1f} lần."
    )


def _salary_coverage_line(summary: pd.DataFrame) -> str:
    enough = summary[summary["total_jobs"] >= 10]
    if len(enough) < 2:
        return ""
    best = enough.loc[enough["salary_coverage_rate"].idxmax()]  # type: ignore
    worst = enough.loc[enough["salary_coverage_rate"].idxmin()]  # type: ignore
    if best.source_name == worst.source_name:
        return ""
    text = (
        f"{best.source_name} ghi lương ở {pct(best.salary_coverage_rate)} số tin, "
        f"{worst.source_name} chỉ {pct(worst.salary_coverage_rate)}. "
        "Nguồn ghi ít thì median chỉ nói về nhóm tin chịu công khai lương."
    )
    if "indeed" in {str(best.source_name).lower(), str(worst.source_name).lower()}:
        text += " Với Indeed, tỷ lệ này tính cả lương do nền tảng ước tính."
    return text


# --- Skills page --------------------------------------------------------


def skills_insights(skills: pd.DataFrame, hot: pd.DataFrame, top_n: int) -> list[str]:
    """skills: skill_name, total_jobs. hot: skill_name, job_count, source_count
    (latest 30-day window)."""
    if skills.empty:
        return []
    ranked = skills.sort_values("total_jobs", ascending=False, kind="stable")
    technical = ranked[~ranked["skill_name"].map(_is_language)].reset_index(drop=True)
    if technical.empty:
        return []
    lines: list[str] = []

    first = technical.iloc[0]
    text = (
        f"{first.skill_name} được yêu cầu nhiều nhất với {int(first.total_jobs):,} tin"
    )
    if len(technical) > 1:
        second = technical.iloc[1]
        if first.total_jobs / second.total_jobs < NEAR_TIE:
            text += (
                f", sát nút với {second.skill_name} ({int(second.total_jobs):,} tin)."
            )
        else:
            text += (
                f", {second.skill_name} theo sau với {int(second.total_jobs):,} tin."
            )
    else:
        text += "."
    english = ranked[ranked["skill_name"].map(_is_language)]
    if not english.empty and english.iloc[0]["total_jobs"] > first.total_jobs:
        text += (
            f" Tiếng Anh xuất hiện ở {int(english.iloc[0]['total_jobs']):,} tin, nhiều hơn mọi kỹ năng chuyên môn, "
            "nhưng là yêu cầu ngôn ngữ nên được tách riêng."
        )
    lines.append(text)

    window = ranked.head(top_n)
    window = window[~window["skill_name"].map(_is_language)]
    if len(window) >= 5:
        last = window.iloc[-1]
        ratio = first.total_jobs / last.total_jobs if last.total_jobs else None
        if ratio and ratio >= 2:
            lines.append(
                f"{first.skill_name} gấp {ratio:.1f} lần {last.skill_name}, kỹ năng nằm cuối bảng top {top_n}. "
                "Phần đuôi của danh sách thưa hơn hẳn phần đầu."
            )
        elif ratio:
            lines.append(
                f"Nhu cầu khá đều: kỹ năng đầu bảng chỉ hơn kỹ năng cuối bảng top {top_n} "
                f"({last.skill_name}) khoảng {ratio:.1f} lần."
            )
        share = window.head(5)["total_jobs"].sum() / window["total_jobs"].sum()
        lines.append(
            f"5 kỹ năng chuyên môn đầu bảng chiếm {share:.0%} lượt nhắc trong top {top_n}. "
            "Một tin có thể yêu cầu nhiều kỹ năng nên đây là tỷ lệ theo lượt nhắc, không theo số tin."
        )

    lines.append(_skill_movers_line(technical, hot, top_n))
    lines.append(_recent_skill_line(technical, hot))
    lines.append(_hot_salary_line(hot))
    lines.append(_skill_tail_line(technical))
    lines.append(_skill_source_mix_line(technical))
    lines.append(_skill_year_salary_line(technical, top_n))
    lines.append(_skill_recent_overlap_line(technical, hot))
    lines.append(_hot_source_breadth_line(hot))
    return _clean(lines)


def _skill_tail_line(technical: pd.DataFrame) -> str:
    if len(technical) < 10:
        return ""
    median = technical["total_jobs"].median()
    return (
        f"Có {len(technical):,} kỹ năng chuyên môn; một nửa trong số đó được nhắc ở dưới {median:,.0f} tin, "
        "tức danh sách có phần đuôi rất dài."
    )


def _skill_source_mix_line(technical: pd.DataFrame) -> str:
    columns = [
        c for c in technical.columns if c.endswith("_jobs") and c != "total_jobs"
    ]
    if not columns:
        return ""
    top = technical.iloc[0]
    counts = {
        c[: -len("_jobs")]: top[c] for c in columns if pd.notna(top[c]) and top[c] > 0
    }
    total = sum(counts.values())
    if len(counts) < 2 or not total:
        return ""
    ordered = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    percents = _whole_percents([count / total for _, count in ordered])
    return (
        f"Các tin yêu cầu {top.skill_name} đến từ: "
        + ", ".join(
            f"{name} {pc}%" for (name, _), pc in list(zip(ordered, percents))[:3]
        )
        + ". Tỷ lệ này phản ánh cả quy mô từng nguồn, không chỉ độ phổ biến của kỹ năng."
    )


def _skill_year_salary_line(technical: pd.DataFrame, top_n: int) -> str:
    if "avg_salary_usd" not in technical.columns:
        return ""
    window = technical.head(top_n)
    paid = window[window["avg_salary_usd"].notna() & (window["avg_salary_usd"] > 0)]
    if len(paid) < 5:
        return ""
    high = paid.loc[paid["avg_salary_usd"].idxmax()]  # type: ignore
    low = paid.loc[paid["avg_salary_usd"].idxmin()]  # type: ignore
    if high.avg_salary_usd / low.avg_salary_usd < 1.3:
        return ""
    return (
        f"Trong top {len(window)} toàn bộ dữ liệu (không tính english), lương trung bình (mean) cao nhất là {high.skill_name} ({usd(high.avg_salary_usd)}) "
        f"và thấp nhất là {low.skill_name} ({usd(low.avg_salary_usd)}). Con số lẫn tin Việt Nam với tin quốc tế "
        "và chưa biết cỡ mẫu từng kỹ năng, nên chỉ để tham khảo."
    )


def _skill_recent_overlap_line(technical: pd.DataFrame, hot: pd.DataFrame) -> str:
    if hot is None or hot.empty or len(technical) < 10:
        return ""
    recent = (
        hot[~hot["skill_name"].map(_is_language)]
        .sort_values("job_count", ascending=False, kind="stable")
        .head(10)
    )
    if len(recent) < 10:
        return ""
    year_top = set(technical.head(10)["skill_name"].astype(str))
    new = [str(n) for n in recent["skill_name"] if str(n) not in year_top]
    text = f"Top 10 của 30 ngày gần nhất trùng {10 - len(new)}/10 với top 10 toàn bộ dữ liệu (không tính english)"
    if new:
        text += f"; mới vào top có {_join(new[:3])}"
    return text + "."


def _hot_source_breadth_line(hot: pd.DataFrame) -> str:
    if hot is None or hot.empty or "source_count" not in hot.columns:
        return ""
    recent = (
        hot[~hot["skill_name"].map(_is_language)]
        .sort_values("job_count", ascending=False, kind="stable")
        .head(10)
    )
    single = recent[recent["source_count"] <= 1]
    if recent.empty or single.empty:
        return ""
    return (
        f"{len(single)}/{len(recent)} kỹ năng trong top 30 ngày chỉ xuất hiện ở một nguồn "
        f"({_join([str(n) for n in single['skill_name'].head(3)])}), nên xu hướng của chúng dễ bị lệch theo nguồn đó."
    )


def _skill_movers_line(technical: pd.DataFrame, hot: pd.DataFrame, top_n: int) -> str:
    """Skills whose rank in the 30-day window differs a lot from the full-year rank.
    Only skills inside the displayed top N, so the reader can find them on the chart."""
    if hot is None or hot.empty:
        return ""
    recent = (
        hot[~hot["skill_name"].map(_is_language)]
        .sort_values("job_count", ascending=False, kind="stable")
        .reset_index(drop=True)
    )
    year_rank = {str(name): i + 1 for i, name in enumerate(technical["skill_name"])}
    moves = []
    for i, name in enumerate(recent["skill_name"]):
        if str(name) in year_rank and year_rank[str(name)] <= top_n:
            moves.append((str(name), year_rank[str(name)], i + 1))
    rising = sorted(
        [m for m in moves if m[1] - m[2] >= RANK_MOVE], key=lambda m: m[2] - m[1]
    )[:2]
    falling = sorted(
        [m for m in moves if m[2] - m[1] >= RANK_MOVE], key=lambda m: m[1] - m[2]
    )[:1]
    parts = [
        f"{name} (hạng {year} trong toàn bộ dữ liệu, hạng {now} trong 30 ngày gần nhất)"
        for name, year, now in rising
    ]
    text = ""
    if parts:
        text = (
            "Đang được nhắc nhiều hơn thường lệ (xếp hạng không tính english): "
            + "; ".join(parts)
            + "."
        )
    if falling:
        name, year, now = falling[0]
        text += f" {name} thì tụt từ hạng {year} xuống hạng {now}."
    if text:
        text += " Bảng 30 ngày không có các nguồn thiếu ngày đăng thật nên một phần thay đổi có thể do cơ cấu nguồn."
    return text.strip()


def _hot_salary_line(hot: pd.DataFrame) -> str:
    """Mean salary gap inside the 30-day top skills (hedged: VN/international mix)."""
    if hot is None or hot.empty or "avg_salary_usd" not in hot.columns:
        return ""
    recent = (
        hot[~hot["skill_name"].map(_is_language)]
        .sort_values("job_count", ascending=False, kind="stable")
        .head(10)
    )
    paid = recent[recent["avg_salary_usd"].notna() & (recent["avg_salary_usd"] > 0)]
    if len(paid) < 5:
        return ""
    high = paid.loc[paid["avg_salary_usd"].idxmax()]  # type: ignore
    low = paid.loc[paid["avg_salary_usd"].idxmin()]  # type: ignore
    if high.avg_salary_usd / low.avg_salary_usd < HOT_SALARY_RATIO:
        return ""
    return (
        f"Trong top {len(recent)} kỹ năng 30 ngày gần nhất, lương trung bình (mean) cao nhất là {high.skill_name} "
        f"({usd(high.avg_salary_usd)}) và thấp nhất là {low.skill_name} ({usd(low.avg_salary_usd)}). "
        "Chênh lệch này lẫn cả khác biệt giữa tin Việt Nam và tin quốc tế, "
        "nên chưa đủ để nói kỹ năng nào trả cao hơn."
    )


def _recent_skill_line(technical: pd.DataFrame, hot: pd.DataFrame) -> str:
    if hot is None or hot.empty:
        return ""
    recent = hot[~hot["skill_name"].map(_is_language)].sort_values(
        "job_count", ascending=False, kind="stable"
    )
    if recent.empty:
        return ""
    top = recent.iloc[0]
    base = (
        f"Trong 30 ngày gần nhất, {top.skill_name} dẫn đầu với {int(top.job_count):,} tin "
        f"(tính trên {int(top.source_count):,} nguồn có ngày đăng thật). "
    )
    if str(top.skill_name) == str(technical.iloc[0]["skill_name"]):
        return base + "Đây cũng là kỹ năng dẫn đầu trong toàn bộ dữ liệu."
    return (
        base + f"Trong toàn bộ dữ liệu thì {technical.iloc[0]['skill_name']} dẫn đầu."
    )


# --- Trends by year -----------------------------------------------------

TOP_SKILLS_FOR_SALARY = 15


def trends_insights(
    yearly: pd.DataFrame, *, is_kaggle: bool, other: pd.DataFrame | None = None
) -> list[str]:
    """Expected columns: skill_name, job_count, demand_rate, jobs_with_salary,
    median_salary_usd, avg_salary_usd (optional)."""
    if yearly.empty:
        return []
    ranked = yearly.sort_values("job_count", ascending=False, kind="stable")
    technical = ranked[~ranked["skill_name"].map(_is_language)]
    if technical.empty:
        return []
    label = "dữ liệu Kaggle" if is_kaggle else "dữ liệu crawl 2026"
    lines: list[str] = []

    top3 = technical.head(3)
    names = _join(
        [f"{row.skill_name} ({row.demand_rate:.0%})" for row in top3.itertuples()]
    )
    demand = f"Trong {label}, ba kỹ năng được nhắc nhiều nhất là {names} (tính theo % tổng số tin)."
    english = ranked[ranked["skill_name"].map(_is_language)]
    if (
        not english.empty
        and english.iloc[0]["job_count"] > technical.iloc[0]["job_count"]
    ):
        demand += (
            f" Tiếng Anh còn nhiều hơn ({english.iloc[0]['demand_rate']:.0%} tin) "
            "nhưng là yêu cầu ngôn ngữ nên không xếp chung."
        )
    lines.append(demand)

    top15 = technical.head(TOP_SKILLS_FOR_SALARY)
    if len(top15) >= 5:
        first, last = top15.iloc[0]["job_count"], top15.iloc[-1]["job_count"]
        if last and first / last < EVEN_DEMAND_RATIO:
            lines.append(
                f"Nhu cầu khá đều: kỹ năng đầu bảng chỉ hơn kỹ năng thứ {len(top15)} khoảng {first / last:.1f} lần."
            )
    lines.append(_trend_breadth_line(technical))
    lines.append(_trend_runner_up_line(technical))
    lines.extend(_trend_salary_lines(top15, is_kaggle))
    lines.append(_trend_demand_vs_salary_line(top15))
    lines.append(_trend_outside_top_line(technical, is_kaggle))
    lines.append(_trend_coverage_line(top15))
    lines.append(_trend_english_line(ranked, technical))
    lines.append(_trend_overlap_line(technical, other, is_kaggle))
    if is_kaggle and not lines[-1]:
        lines.append(
            "Kaggle là dữ liệu mô phỏng về việc làm AI/ML nên thứ hạng kỹ năng ở đây chỉ để tập phân tích."
        )
    return _clean(lines)


def _trend_breadth_line(technical: pd.DataFrame) -> str:
    total = len(technical)
    if total < 10:
        return ""
    common = int((technical["demand_rate"] >= 0.10).sum())
    niche = int((technical["demand_rate"] >= 0.01).sum())
    mentions = technical["job_count"].sum()
    top5 = technical.head(5)["job_count"].sum() / mentions if mentions else 0.0
    if common == total:
        spread = f"cả {total:,} kỹ năng đều xuất hiện ở ít nhất 10% tin"
    elif niche == total:
        spread = f"{common} kỹ năng xuất hiện ở ít nhất 10% tin, mọi kỹ năng còn lại đều ở ít nhất 1% tin"
    else:
        spread = f"{common} kỹ năng xuất hiện ở ít nhất 10% tin, {niche} kỹ năng ở ít nhất 1% tin"
    return (
        f"Có {total:,} kỹ năng kỹ thuật được nhắc; {spread}. "
        f"5 kỹ năng đầu chiếm {top5:.0%} tổng số lượt nhắc."
    )


def _trend_runner_up_line(technical: pd.DataFrame) -> str:
    if len(technical) < 10:
        return ""
    rest = technical.iloc[3:10]
    names = _join(
        [f"{row.skill_name} ({row.demand_rate:.0%})" for row in rest.itertuples()]
    )
    first, tenth = technical.iloc[0]["job_count"], technical.iloc[9]["job_count"]
    text = f"Hạng 4 đến 10 (không tính english) là {names}."
    if tenth:
        text += f" Kỹ năng đầu bảng nhiều gấp {first / tenth:.1f} lần kỹ năng thứ 10."
    return text


def _trend_demand_vs_salary_line(top15: pd.DataFrame) -> str:
    rows = top15[
        top15["median_salary_usd"].notna()
        & (top15["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    if len(rows) < 8 or rows["median_salary_usd"].nunique() < 3:
        return ""
    mid = rows["median_salary_usd"].median()
    spread = rows["median_salary_usd"].max() - rows["median_salary_usd"].min()
    if mid and spread / mid < FLAT_SALARY_GAP:
        return ""  # medians are practically equal, ranking them is noise
    rho = rows["job_count"].rank().corr(rows["median_salary_usd"].rank())
    if pd.isna(rho):
        return ""
    head = f"Trong {len(rows)} kỹ năng đủ mẫu lương (không tính english)"
    if abs(rho) < 0.3:
        return (
            f"{head}, thứ hạng nhu cầu và thứ hạng lương median gần như không liên quan "
            f"(tương quan {rho:+.2f}): kỹ năng được nhắc nhiều không đồng nghĩa lương cao hơn, và ngược lại."
        )
    meaning = (
        "kỹ năng được nhắc nhiều hơn có xu hướng lương median cao hơn"
        if rho > 0
        else "kỹ năng được nhắc nhiều hơn lại có xu hướng lương median thấp hơn"
    )
    return (
        f"{head}, thứ hạng nhu cầu và thứ hạng lương median có tương quan {rho:+.2f}: {meaning}. "
        "Đây chỉ là tương quan trên các kỹ năng trong bảng, chưa phải quan hệ nhân quả."
    )


def _trend_outside_top_line(technical: pd.DataFrame, is_kaggle: bool) -> str:
    outside = technical.iloc[TOP_SKILLS_FOR_SALARY:]
    outside = outside[
        outside["median_salary_usd"].notna()
        & (outside["jobs_with_salary"] >= MIN_SALARY_SAMPLE)
    ]
    if outside.empty:
        return ""
    best = outside.loc[outside["median_salary_usd"].idxmax()]  # type: ignore
    text = (
        f"Ngoài top {TOP_SKILLS_FOR_SALARY} theo nhu cầu, {best.skill_name} có median lương cao nhất "
        f"({usd(best.median_salary_usd)}/năm, n={int(best.jobs_with_salary):,}, nhắc ở {best.demand_rate:.0%} tin)."
    )
    if not is_kaggle:
        text += " Kỹ năng ít gặp thường chỉ có vài chục tin ghi lương nên con số dễ dao động."
    return text


def _trend_coverage_line(top15: pd.DataFrame) -> str:
    rows = top15[top15["job_count"] > 0]
    if len(rows) < 5:
        return ""
    rate = rows["jobs_with_salary"] / rows["job_count"]
    if rate.min() >= FULL_COVERAGE:
        return f"Mọi tin nhắc tới {len(rows)} kỹ năng đầu bảng (không tính english) đều ghi lương."
    low = rows.loc[rate.idxmin()]  # type: ignore
    return (
        f"Trong {len(rows)} kỹ năng đầu bảng (không tính english), trung bình {rate.mean():.0%} tin nhắc kỹ năng có ghi lương "
        f"(thấp nhất: {low.skill_name} {rate.min():.0%}); kỹ năng nào ít ghi lương thì median của nó chỉ nói về nhóm tin công khai lương."
    )


def _trend_english_line(ranked: pd.DataFrame, technical: pd.DataFrame) -> str:
    english = ranked[ranked["skill_name"].map(_is_language)]
    if english.empty or technical.empty:
        return ""
    if english.iloc[0]["job_count"] > technical.iloc[0]["job_count"]:
        return ""  # already stated next to the top skills
    return f"Tiếng Anh được nhắc ở {english.iloc[0]['demand_rate']:.0%} tin; đây là yêu cầu ngôn ngữ nên không xếp chung với kỹ năng kỹ thuật."


def _trend_overlap_line(
    technical: pd.DataFrame, other: pd.DataFrame | None, is_kaggle: bool
) -> str:
    """Top-10 overlap with the other cohort (2026 crawl <-> Kaggle)."""
    if other is None or other.empty:
        return ""
    theirs = other[~other["skill_name"].map(_is_language)].sort_values(
        "job_count", ascending=False, kind="stable"
    )
    if len(technical) < 10 or len(theirs) < 10:
        return ""
    mine_label = "Kaggle" if is_kaggle else "dữ liệu crawl 2026"
    other_label = "dữ liệu crawl 2026" if is_kaggle else "Kaggle"
    top_mine = list(technical.head(10)["skill_name"])
    top_theirs = list(theirs.head(10)["skill_name"])
    shared = [name for name in top_mine if name in top_theirs]
    text = (
        f"So với {other_label}, top 10 kỹ năng (không tính english) của {mine_label} trùng {len(shared)}/10"
        + (f" ({_join(shared[:5])})." if shared else ".")
    )
    mine_rate = technical.set_index("skill_name")["demand_rate"]
    their_rate = theirs.set_index("skill_name")["demand_rate"]
    gaps = {
        name: mine_rate.get(name, 0.0) - their_rate.get(name, 0.0)
        for name in dict.fromkeys(top_mine + top_theirs)
    }
    up = max(gaps, key=lambda name: gaps[name])
    if gaps[up] >= DE_SKILL_GAP:
        text += (
            f" {up} có ở {mine_rate.get(up, 0.0):.0%} tin {mine_label} "
            f"{_but_only(their_rate.get(up, 0.0), other_label)}."
        )
    return text + (
        " Kaggle là dữ liệu mô phỏng nên khác biệt này không phản ánh thị trường thật."
    )


def _trend_salary_lines(top15: pd.DataFrame, is_kaggle: bool) -> list[str]:
    with_median = top15[top15["median_salary_usd"].notna()]
    reliable = with_median[with_median["jobs_with_salary"] >= MIN_SALARY_SAMPLE]
    thin = len(with_median) - len(reliable)
    if reliable.empty:
        return ["Chưa kỹ năng nào trong top có đủ tin ghi lương để so sánh median."]
    low, high = reliable["median_salary_usd"].min(), reliable["median_salary_usd"].max()
    mid = reliable["median_salary_usd"].median()
    medians = reliable.set_index("skill_name")["median_salary_usd"]
    best_names = _join(sorted(_tied_names(medians, high, 0)))
    worst_names = _join(sorted(_tied_names(medians, low, 0)))
    best = reliable.loc[reliable["median_salary_usd"].idxmax()]  # type: ignore
    lines = []
    if mid and (high - low) / mid < FLAT_SALARY_GAP:
        head = (
            f"Median lương giữa các kỹ năng gần như bằng nhau: từ {usd(low)} đến {usd(high)} "
            f"(chênh {(high - low) / mid:.0%})"
        )
        if low != high:
            lines.append(
                f"{head}. Cao nhất là {best_names}, thấp nhất là {worst_names}, "
                "khoảng cách nhỏ đến mức chưa đủ để xếp hạng kỹ năng theo lương."
            )
        else:
            lines.append(f"{head}, chưa đủ khác biệt để xếp hạng kỹ năng theo lương.")
    else:
        text = (
            f"{best_names} có median lương cao nhất ({usd(best.median_salary_usd)}/năm, n={int(best.jobs_with_salary):,}), "
            f"{worst_names} thấp nhất ({usd(low)}/năm)."
        )
        if not is_kaggle:
            text += (
                " Tin Việt Nam và quốc tế đang tính chung nên kỹ năng hay gặp ở tin quốc tế sẽ có median cao hơn, "
                "chưa chắc do bản thân kỹ năng."
            )
        lines.append(text)
    lines.append(_mean_vs_median_line(reliable))
    if thin:
        lines.append(
            f"{thin} kỹ năng trong top có dưới {MIN_SALARY_SAMPLE} tin ghi lương nên được bỏ khỏi phần so sánh median."
        )
    return lines


def _mean_vs_median_line(reliable: pd.DataFrame) -> str:
    if "avg_salary_usd" not in reliable.columns:
        return ""
    rows = reliable[
        reliable["avg_salary_usd"].notna() & (reliable["median_salary_usd"] > 0)
    ]
    if len(rows) < 3:
        return ""
    gaps = (rows["avg_salary_usd"] - rows["median_salary_usd"]) / rows[
        "median_salary_usd"
    ]
    if gaps.median() < 0.10 or (gaps < 0.05).any():
        return ""
    sample = rows.iloc[0]
    return (
        f"Ở mọi kỹ năng trong bảng, mean đều cao hơn median khoảng {gaps.median():.0%} "
        f"(như {sample.skill_name}: {usd(sample.avg_salary_usd)} so với {usd(sample.median_salary_usd)}), "
        "tức là có một nhóm tin lương cao kéo mean lên. Median là con số sát hơn."
    )


# --- Work type ----------------------------------------------------------

ARRANGEMENT_ORDER = ["Remote", "Hybrid", "On-site"]


def _arrangement_shares(rows: pd.DataFrame) -> tuple[dict[str, float], int, int]:
    by = rows.groupby("work_arrangement")["job_count"].sum()
    unknown = int(by.get("Unknown", 0))
    known = int(by.drop("Unknown", errors="ignore").sum())
    shares = {
        name: by.get(name, 0) / known
        for name in ARRANGEMENT_ORDER
        if known and by.get(name, 0)
    }
    return shares, known, unknown


def _but_only(rate: float, label: str) -> str:
    if rate < 0.005:
        return f"nhưng gần như không có ở {label}"
    return f"nhưng chỉ {rate:.0%} ở {label}"


def _whole_percents(fractions) -> list[int]:
    values = [max(float(v), 0.0) * 100 for v in fractions]
    if not values:
        return []
    if abs(sum(values) - 100) > 0.01:
        return [int(v + 0.5) for v in values]
    floors = [math.floor(v + 1e-9) for v in values]
    order = sorted(
        range(len(values)), key=lambda i: values[i] - floors[i], reverse=True
    )
    for index in order[: max(100 - sum(floors), 0)]:
        floors[index] += 1
    return floors


def _shares_text(shares: dict[str, float]) -> str:
    percents = _whole_percents(shares.values())
    return ", ".join(f"{name} {pc}%" for name, pc in zip(shares, percents))


def work_type_insights(filtered: pd.DataFrame) -> list[str]:
    """Columns: market_year, source_name, employment_type, work_arrangement, job_count."""
    if filtered.empty:
        return []
    kind = scope_kind(filtered["source_name"].unique())
    total = int(filtered["job_count"].sum())
    shares, known, unknown = _arrangement_shares(filtered)
    years = sorted(filtered["market_year"].dropna().astype(int).unique())
    lines: list[str] = []

    if kind == "kaggle":
        year = f" {years[0]}" if len(years) == 1 else ""
        lines.append(f"Kaggle{year} có {total:,} tin.")
    elif kind == "single":
        lines.append(f"Riêng {filtered['source_name'].iloc[0]}: {total:,} tin.")

    if not known:
        lines.append(
            "Không tin nào nói rõ hình thức làm việc (Remote, Hybrid, On-site)."
        )
    else:
        if unknown:
            lines.append(
                f"{unknown:,}/{total:,} tin ({unknown / total:.0%}) không nói rõ hình thức làm việc. "
                f"Trong {known:,} tin còn lại: {_shares_text(shares)}."
            )
        else:
            lines.append(
                f"Tin nào cũng ghi rõ hình thức làm việc: {_shares_text(shares)}."
            )
        if kind == "mixed":
            lines.append(_per_source_arrangement(filtered))
            lines.append(_arrangement_extremes_line(filtered))
            lines.append(_remote_origin_line(filtered))
        elif kind == "kaggle":
            lines.append(
                "Kaggle là dữ liệu mô phỏng nên tỷ lệ này không nói gì về thị trường thật."
            )
        lines.append(_flexible_line(shares))
        lines.append(
            _dominant_ratio_line(shares, filtered if kind == "mixed" else None)
        )
    lines.append(_employment_line(filtered, total))
    if known:
        lines.append(_employment_cross_line(filtered))
        lines.append(_arrangement_coverage_line(filtered))
    if kind in ("single", "kaggle"):
        lines.append(_arrangement_salary_line(filtered))
    lines.append(_arrangement_year_line(filtered))
    return _clean(lines)


def _flexible_line(shares: dict[str, float]) -> str:
    if len(shares) < 2 or not {"Remote", "Hybrid"} & set(shares):
        return ""
    flexible = shares.get("Remote", 0.0) + shares.get("Hybrid", 0.0)
    return f"Cộng Remote và Hybrid, {flexible:.0%} tin cho phép làm ngoài văn phòng ít nhất một phần."


def _main_source(filtered: pd.DataFrame, arrangement: str) -> str | None:
    by_source = (
        filtered[filtered["work_arrangement"] == arrangement]
        .groupby("source_name")["job_count"]
        .sum()
    )
    return str(by_source.idxmax()) if by_source.sum() else None


def _dominant_ratio_line(
    shares: dict[str, float], filtered: pd.DataFrame | None = None
) -> str:
    ranked = sorted(shares.items(), key=lambda item: item[1], reverse=True)
    if len(ranked) < 2 or not ranked[1][1]:
        return ""
    if filtered is not None and _main_source(filtered, ranked[0][0]) != _main_source(
        filtered, ranked[1][0]
    ):
        return ""
    ratio = ranked[0][1] / ranked[1][1]
    if ratio < 1.5:
        return f"{ranked[0][0]} và {ranked[1][0]} có tỷ trọng khá gần nhau ({ranked[0][1]:.0%} và {ranked[1][1]:.0%})."
    return f"{ranked[0][0]} nhiều gấp khoảng {ratio:.1f} lần {ranked[1][0]}."


def _known_share_by_source(
    filtered: pd.DataFrame, min_known: int = 30
) -> dict[str, tuple[dict[str, float], int, int, int]]:
    out = {}
    for source, rows in filtered.groupby("source_name"):
        shares, known, unknown = _arrangement_shares(rows)
        out[str(source)] = (shares, known, unknown, int(rows["job_count"].sum()))
    return out


def _arrangement_extremes_line(filtered: pd.DataFrame) -> str:
    per = _known_share_by_source(filtered)
    unknown_rate = {
        name: unknown / total
        for name, (_, _, unknown, total) in per.items()
        if total >= MIN_SALARY_SAMPLE
    }
    parts = []
    if len(unknown_rate) >= 2:
        high, low = (
            max(unknown_rate, key=unknown_rate.get),  # type: ignore
            min(unknown_rate, key=unknown_rate.get),  # type: ignore
        )
        if unknown_rate[high] - unknown_rate[low] >= COVERAGE_GAP:
            highs = _join(
                sorted(_tied_names(pd.Series(unknown_rate), unknown_rate[high]))
            )
            lows = _join(
                sorted(_tied_names(pd.Series(unknown_rate), unknown_rate[low]))
            )
            parts.append(
                f"Tỷ lệ tin không nói rõ hình thức làm việc cao nhất ở {highs} ({unknown_rate[high]:.0%}), thấp nhất ở {lows} ({unknown_rate[low]:.0%})."
            )
    remote = {
        name: shares.get("Remote", 0.0)
        for name, (shares, known, unknown, total) in per.items()
        if known >= MIN_SALARY_SAMPLE and not _only_one_label(shares, unknown, total)
    }
    if len(remote) >= 2:
        high, low = max(remote, key=remote.get), min(remote, key=remote.get)  # type: ignore
        if remote[high] - remote[low] >= 0.10:
            high_names = sorted(_tied_names(pd.Series(remote), remote[high]))
            low_names = sorted(_tied_names(pd.Series(remote), remote[low]))
            text = (
                f"Remote chiếm cao nhất ở {_join(high_names)} ({remote[high]:.0%} tin có nêu hình thức), "
                f"thấp nhất ở {_join(low_names)} ({remote[low]:.0%})."
            )
            only = [n for n in high_names if n.lower() in REMOTE_ONLY_SOURCES]
            if only:
                text += f" {_join(only)} vốn là bảng việc làm remote nên mức này là đương nhiên."
            parts.append(text)
    return " ".join(parts)


def _remote_origin_line(filtered: pd.DataFrame) -> str:
    remote = filtered[filtered["work_arrangement"] == "Remote"]
    by_source = (
        remote.groupby("source_name")["job_count"].sum().sort_values(ascending=False)
    )
    total = by_source.sum()
    if len(by_source) < 2 or not total:
        return ""
    share = by_source.iloc[0] / total
    if share < 0.5:
        return ""
    return f"{share:.0%} tin Remote đến từ {by_source.index[0]}, nên tỷ lệ Remote chung phụ thuộc nhiều vào nguồn này."


def _employment_cross_line(filtered: pd.DataFrame) -> str:
    rows = filtered[
        filtered["work_arrangement"].isin(ARRANGEMENT_ORDER)
        & ~filtered["employment_type"].isin(sorted(PLACEHOLDER_LABELS | {"Unknown"}))
        & filtered["employment_type"].notna()
    ]
    overall = (
        rows.groupby("employment_type")["job_count"].sum().sort_values(ascending=False)
    )
    if len(overall) < 2 or overall.sum() < MIN_SALARY_SAMPLE:
        return ""
    lead = overall.index[0]
    shares = {}
    for name in ARRANGEMENT_ORDER:
        part = rows[rows["work_arrangement"] == name]
        if part["job_count"].sum() >= MIN_SALARY_SAMPLE:
            shares[name] = (
                part.loc[part["employment_type"] == lead, "job_count"].sum()
                / part["job_count"].sum()
            )
    if len(shares) < 2:
        return ""
    text = (
        f"Tỷ lệ {lead} (trong tin có công bố loại hợp đồng) theo hình thức làm việc: "
        + ", ".join(f"{name} {value:.0%}" for name, value in shares.items())
    )
    return text + (
        ". Gần như không đổi giữa các hình thức."
        if max(shares.values()) - min(shares.values()) < 0.10
        else "."
    )


def _arrangement_coverage_line(filtered: pd.DataFrame) -> str:
    if "jobs_with_salary" not in filtered.columns:
        return ""
    known = filtered[filtered["work_arrangement"].isin(ARRANGEMENT_ORDER)]
    grouped = known.groupby("work_arrangement")[["job_count", "jobs_with_salary"]].sum()
    grouped = grouped[grouped["job_count"] >= MIN_SALARY_SAMPLE]
    grouped = grouped.reindex([n for n in ARRANGEMENT_ORDER if n in grouped.index])
    if len(grouped) < 2:
        return ""
    rate = grouped["jobs_with_salary"] / grouped["job_count"]
    if (rate >= FULL_COVERAGE).all():
        return ""
    text = (
        "Tỷ lệ tin ghi lương theo hình thức làm việc: "
        + ", ".join(f"{n} {v:.0%}" for n, v in rate.items())
        + "."
    )
    if rate.max() - rate.min() >= COVERAGE_GAP:
        text += " Chênh khá rõ, nên so lương giữa các hình thức cần thận trọng."
    return text


def _arrangement_year_line(filtered: pd.DataFrame) -> str:
    years = sorted(filtered["market_year"].dropna().astype(int).unique())
    if len(years) < 2:
        return ""
    parts = []
    for year in years:
        shares, known, _ = _arrangement_shares(
            filtered[filtered["market_year"] == year]
        )
        if not known:
            return ""
        parts.append(f"{year}: {_shares_text(shares)}")
    return (
        "Theo năm, "
        + "; ".join(parts)
        + ". Các năm khác nhau về nguồn và độ dài dữ liệu nên đây là so sánh bộ dữ liệu, không phải xu hướng."
    )


def _arrangement_salary_line(filtered: pd.DataFrame) -> str:
    """Job-weighted mean salary per arrangement."""
    needed = {"jobs_with_salary", "avg_salary_usd"}
    if not needed <= set(filtered.columns):
        return ""
    rows = filtered[
        filtered["work_arrangement"].isin(ARRANGEMENT_ORDER)
        & filtered["avg_salary_usd"].notna()
        & (filtered["jobs_with_salary"] > 0)
    ]
    if rows.empty:
        return ""
    grouped = rows.assign(weighted=rows["avg_salary_usd"] * rows["jobs_with_salary"])
    grouped = grouped.groupby("work_arrangement")[
        ["weighted", "jobs_with_salary"]
    ].sum()
    grouped = grouped[grouped["jobs_with_salary"] >= MIN_SALARY_SAMPLE]
    if len(grouped) < 2:
        return ""
    means = (grouped["weighted"] / grouped["jobs_with_salary"]).reindex(
        [name for name in ARRANGEMENT_ORDER if name in grouped.index]
    )
    parts = _join([f"{name} {usd(value)}" for name, value in means.items()])
    text = (
        f"Lương trung bình (mean, không phải median) theo hình thức làm việc: {parts}."
    )
    if means.max() / means.min() < 1.1:
        text += (
            " Ba mức gần như ngang nhau."
            if len(means) == 3
            else " Hai mức gần như ngang nhau."
        )
    return text


def _only_one_label(shares: dict[str, float], unknown: int, total: int) -> bool:
    return len(shares) == 1 and total > 0 and unknown / total >= 0.5


def _per_source_arrangement(filtered: pd.DataFrame) -> str:
    parts, one_label, any_unknown = [], [], False
    for source, rows in filtered.groupby("source_name"):
        shares, known, unknown = _arrangement_shares(rows)
        if not (known and shares):
            continue
        if _only_one_label(shares, unknown, known + unknown):
            one_label.append(
                (str(source), next(iter(shares)), unknown / (known + unknown))
            )
            continue
        any_unknown = any_unknown or bool(unknown)
        top = max(shares, key=lambda name: shares[name])
        parts.append((known, f"{source} nghiêng về {top} ({shares[top]:.0%})"))
    if len(parts) < 2:
        return ""
    parts.sort(key=lambda item: item[0], reverse=True)
    basis = " (tỷ lệ tính trong tin có nêu hình thức)" if any_unknown else ""
    text = (
        f"Mỗi nguồn một kiểu{basis}: "
        + "; ".join(label for _, label in parts[:4])
        + ". Tỷ lệ chung chủ yếu do cơ cấu nguồn quyết định, nên chọn từng nguồn để đọc cho đúng."
    )
    for source, label, unknown_rate in one_label:
        text += (
            f" {source} chỉ gắn nhãn {label} ({unknown_rate:.0%} tin không nêu hình thức) "
            "nên không đem ra so với nguồn khác."
        )
    return text


def _employment_line(filtered: pd.DataFrame, total: int) -> str:
    by = filtered.groupby("employment_type")["job_count"].sum()
    unknown = int(by.get("Unknown", 0))
    known = by.drop("Unknown", errors="ignore").sort_values(ascending=False)
    if known.empty:
        return "Không tin nào công bố loại hợp đồng."
    if len(known) >= 3 and known.max() <= known.min() * 1.1:
        text = f"Các loại hợp đồng chia khá đều (từ {int(known.min()):,} đến {int(known.max()):,} tin)"
    else:
        text = f"Về loại hợp đồng, {known.index[0]} chiếm {known.iloc[0] / known.sum():.0%} số tin có công bố"
    text += f"; {unknown / total:.0%} tin không công bố." if unknown else "."
    return text


# --- Data Engineer ------------------------------------------------------


def data_engineer_insights(
    filtered: pd.DataFrame,
    history: pd.DataFrame | None = None,
    *,
    agency_pattern: str | None = None,
) -> list[str]:
    """One row per job. Columns: market_year, source_name, market_scope, city,
    country (optional), salary_mid_usd, skills (list[str]). `history` is the
    same frame without the year/source filters, used to compare with other years."""
    if filtered.empty:
        return []
    kind = scope_kind(filtered["source_name"].unique())
    n = len(filtered)
    years = sorted(filtered["market_year"].dropna().astype(int).unique())
    lines: list[str] = []

    if kind == "kaggle":
        year = f" {years[0]}" if len(years) == 1 else ""
        scopes = sorted(filtered["market_scope"].dropna().unique())
        scope_text = (
            "toàn bộ là tin quốc tế"
            if scopes == ["International"]
            else f"thuộc nhóm {_join(scopes)}"
        )
        first = f"Kaggle{year} có {n:,} tin Data Engineer, {scope_text}."
        if years == [2025]:
            first += " Dữ liệu chỉ chạy đến tháng 4/2025."
        first += " Đây là dữ liệu mô phỏng, không phải tin tuyển dụng thật."
        lines.append(first)
    elif kind == "single":
        lines.append(f"{filtered['source_name'].iloc[0]} có {n:,} tin Data Engineer.")
    else:
        counts = filtered["source_name"].value_counts()
        lines.append(
            f"{counts.index[0]} có nhiều tin Data Engineer nhất: {counts.iloc[0]:,}/{n:,} tin ({counts.iloc[0] / n:.0%})."
        )
    if n < MIN_SALARY_SAMPLE:
        lines.append(
            f"Mới có {n:,} tin nên các tỷ lệ dưới đây dao động mạnh, chỉ nên xem như gợi ý."
        )

    lines.append(_de_skill_line(filtered, n))
    lines.append(_de_skill_next_line(filtered))
    lines.append(_de_skill_depth_line(filtered))
    lines.append(_de_salary_line(filtered, n, kind))
    lines.append(_de_place_line(filtered, kind))
    lines.append(_de_arrangement_line(filtered, n))
    lines.append(_de_level_line(filtered, kind))
    lines.append(_de_company_line(filtered, agency_pattern))
    lines.extend(_de_compare_lines(filtered, history))
    return _clean(lines)


def _de_skill_line(filtered: pd.DataFrame, n: int) -> str:
    counts = (
        filtered.assign(job_no=range(n))[["job_no", "skills"]]
        .explode("skills")
        .dropna()
        .drop_duplicates()
    )
    counts = (
        counts[counts["skills"] != ""]
        .groupby("skills")
        .size()
        .sort_values(ascending=False)
    )
    if counts.empty:
        return "Các tin này không ghi kỹ năng."
    english = int(
        counts[counts.index.astype(str).str.lower().isin(LANGUAGE_SKILLS)].sum()
    )
    technical = counts[~counts.index.astype(str).str.lower().isin(LANGUAGE_SKILLS)]
    if technical.empty:
        return ""
    names = _join(
        [f"{name} ({count / n:.0%} tin)" for name, count in technical.head(3).items()]
    )
    text = f"Kỹ năng hay gặp nhất: {names}."
    if english and english >= technical.iloc[0]:
        text += f" Tiếng Anh xuất hiện ở {english:,} tin nhưng là yêu cầu ngôn ngữ nên được tách riêng."
    return text


def _de_salary_line(filtered: pd.DataFrame, n: int, kind: str) -> str:
    salary = filtered["salary_mid_usd"].dropna()
    if salary.empty:
        return "Chưa có tin nào ghi lương nên chưa tính được median."
    coverage = len(salary) / n
    text = f"{len(salary):,}/{n:,} tin ({coverage:.0%}) ghi lương, median {usd(salary.median())}/năm."
    if coverage < FULL_COVERAGE:
        text += " Con số này chỉ nói về nhóm tin chịu công khai lương."
    if kind in ("mixed", "vietnam"):
        per_source = (
            filtered.dropna(subset=["salary_mid_usd"])
            .groupby("source_name")["salary_mid_usd"]
            .agg(["median", "count"])
        )
        enough = per_source[per_source["count"] >= MIN_SALARY_SAMPLE]
        if len(enough) >= 2:
            high, low = enough["median"].idxmax(), enough["median"].idxmin()
            text += (
                f" Theo từng nguồn, {high} cao nhất ({usd(enough.loc[high, 'median'])}) "  # type: ignore
                f"và {low} thấp nhất ({usd(enough.loc[low, 'median'])})."  # type: ignore
            )
        thin = per_source[per_source["count"] < MIN_SALARY_SAMPLE]
        if len(thin) == len(per_source):
            text += (
                f" Cả {len(thin)} nguồn đều có dưới {MIN_SALARY_SAMPLE} tin ghi lương, "
                "nên boxplot theo nguồn chưa ổn định, chỉ nên xem như gợi ý."
            )
        elif not thin.empty:
            text += (
                f" {_join(list(thin.index))} có dưới {MIN_SALARY_SAMPLE} tin ghi lương "
                "nên boxplot của các nguồn này chưa ổn định."
            )
    return text


def _de_place_line(filtered: pd.DataFrame, kind: str) -> str:
    cities = filtered["city"].dropna().astype(str).str.strip()
    non_place = cities.map(_is_non_place).astype(bool)
    cities = cities[~cities.isin(["", "—"]) & ~non_place]
    if len(cities) >= MIN_SALARY_SAMPLE:
        counts = cities.value_counts()
        head = f"Về địa điểm (trong {len(cities):,} tin có ghi thành phố): "
        if len(counts) == 1:
            return head + f"toàn bộ ở {counts.index[0]}."
        top = counts.head(3)
        rest = len(cities) - int(top.sum())
        fractions = [count / len(cities) for count in top.values]
        if rest:
            fractions.append(rest / len(cities))
        percents = _whole_percents(fractions)
        text = head + _join([f"{name} {pc}%" for name, pc in zip(top.index, percents)])
        if rest:
            text += f"; {len(counts) - 3} thành phố khác chiếm {percents[-1]}%"
        return text + "."
    if "country" in filtered.columns:
        countries = filtered["country"].dropna().astype(str).str.strip()
        countries = countries[countries != ""]
        if len(countries) >= MIN_SALARY_SAMPLE and countries.nunique() > 1:
            counts = countries.value_counts()
            return (
                f"Về quốc gia, {counts.index[0]} chiếm {counts.iloc[0] / len(countries):.0%} "
                f"({counts.iloc[0]:,} tin), tiếp theo là {counts.index[1]} ({counts.iloc[1]:,})."
            )
    return ""


def _known_values(filtered: pd.DataFrame, column: str) -> pd.Series:
    if column not in filtered.columns:
        return pd.Series(dtype=str)
    values = filtered[column].dropna().astype(str).str.strip()
    return values[~values.str.lower().isin(sorted(PLACEHOLDER_LABELS))]


def _de_arrangement_line(filtered: pd.DataFrame, n: int) -> str:
    known = _known_values(filtered, "work_arrangement")
    if len(known) < MIN_SALARY_SAMPLE:
        return ""
    counts = known.value_counts()
    percents = _whole_percents(counts / len(known))
    parts = _join(
        [f"{name} {pc}%" for name, pc in list(zip(counts.index, percents))[:3]]
    )
    text = f"Hình thức làm việc (trong {len(known):,} tin có ghi): {parts}."
    if len(known) < n:
        text += f" {n - len(known):,} tin không nói rõ."
    return text


CODE_LEVELS = frozenset({"entry", "mid", "senior", "executive"})
_JUNIOR = re.compile(
    r"fresher|intern|thực tập|entry|graduate|junior|\bjr\b|không yêu cầu|no experience",
    re.IGNORECASE,
)
_MID = re.compile(r"\bmid\b|middle|intermediate|trung cấp", re.IGNORECASE)
_SENIOR = re.compile(
    r"senior|\bsr\b|lead|principal|staff|manager|executive|trưởng", re.IGNORECASE
)
GROUP_LABELS = {
    "junior": "fresher/junior (dưới 3 năm)",
    "mid": "mid (3–4 năm)",
    "senior": "senior (từ 5 năm hoặc ghi Senior)",
}


def _experience_group(text) -> tuple[str, int | None] | None:
    """Free-text requirement -> (group, years). Words win over numbers."""
    value = str(text).strip().lower()
    codes = {"entry": "junior", "mid": "mid", "senior": "senior", "executive": "senior"}
    if value in codes:
        return codes[value], None
    years_match = re.search(r"(\d+)", value)
    years = int(years_match.group(1)) if years_match else None
    if years is not None and re.search(r"tháng|month", value):
        years = 0
    if _SENIOR.search(value):
        return "senior", years
    if _JUNIOR.search(value):
        return "junior", years
    if _MID.search(value):
        return "mid", years
    if years is None:
        return None
    if years < 3:
        return "junior", years
    return ("mid" if years < 5 else "senior"), years


def _de_level_line(filtered: pd.DataFrame, kind: str) -> str:
    known = _known_values(filtered, "experience_level")
    if len(known) < MIN_SALARY_SAMPLE:
        return ""
    if known.str.lower().isin(CODE_LEVELS).mean() >= 0.9:
        return _de_level_codes_line(filtered, kind, known)
    parsed = known.map(_experience_group).dropna()
    if len(parsed) < MIN_SALARY_SAMPLE:
        return ""
    groups = parsed.map(lambda item: item[0])  # type: ignore
    counts = groups.value_counts()
    present = [name for name in ("junior", "mid", "senior") if counts.get(name, 0)]
    percents = _whole_percents([counts[name] / len(parsed) for name in present])
    shares = _join(
        [f"{GROUP_LABELS[name]} {pc}%" for name, pc in zip(present, percents)]
    )
    text = (
        f"Kinh nghiệm yêu cầu (đọc được ở {len(parsed):,}/{len(known):,} tin có ghi): "
        f"{shares}."
    )
    years = [item[1] for item in parsed if item[1] is not None]
    if len(years) >= 10:
        mode = pd.Series(years).value_counts()
        text += f" Số năm hay gặp nhất là {int(mode.index[0])} năm ({int(mode.iloc[0])} tin)."
    if kind == "mixed" or "salary_mid_usd" not in filtered.columns:
        return text
    paid = pd.DataFrame(
        {"group": groups, "salary": filtered.loc[groups.index, "salary_mid_usd"]}
    ).dropna()
    per_group = paid.groupby("group")["salary"].agg(["median", "count"])
    enough = per_group[per_group["count"] >= MIN_SALARY_SAMPLE]
    if len(enough) >= 2:
        high, low = enough["median"].idxmax(), enough["median"].idxmin()
        if enough.loc[high, "median"] > enough.loc[low, "median"]:  # type: ignore
            text += (
                f" Theo median, nhóm {high} cao nhất ({usd(enough.loc[high, 'median'])}/năm) "  # type: ignore
                f"và nhóm {low} thấp nhất ({usd(enough.loc[low, 'median'])}/năm)."  # type: ignore
            )
    return text


def _de_level_codes_line(filtered: pd.DataFrame, kind: str, known: pd.Series) -> str:
    counts = known.value_counts()
    text = (
        f"Cấp bậc hay gặp nhất là {counts.index[0]} "
        f"({counts.iloc[0] / len(known):.0%} trong {len(known):,} tin có ghi)."
    )
    if kind == "mixed" or "salary_mid_usd" not in filtered.columns:
        return text
    paid = filtered.assign(level=filtered["experience_level"].astype(str).str.strip())
    paid = paid[paid["level"].isin(counts.index) & paid["salary_mid_usd"].notna()]
    per_level = paid.groupby("level")["salary_mid_usd"].agg(["median", "count"])
    enough = per_level[per_level["count"] >= MIN_SALARY_SAMPLE]
    if len(enough) >= 2:
        high, low = enough["median"].idxmax(), enough["median"].idxmin()
        if high != low and enough.loc[high, "median"] > enough.loc[low, "median"]:  # type: ignore
            text += (
                f" Theo median, {high} cao nhất ({usd(enough.loc[high, 'median'])}/năm) "  # type: ignore
                f"và {low} thấp nhất ({usd(enough.loc[low, 'median'])}/năm)."  # type: ignore
            )
    return text


def _skill_list(value) -> list[str]:
    if isinstance(value, str) or not hasattr(value, "__iter__"):
        return []
    return [str(item) for item in value if str(item).strip()]


def _de_skill_next_line(filtered: pd.DataFrame) -> str:
    shares = _de_skill_shares(filtered)
    if len(shares) < 6:
        return ""
    rest = shares.iloc[3:6]
    return (
        "Tiếp theo là "
        + _join([f"{name} ({share:.0%})" for name, share in rest.items()])
        + "."
    )


def _de_skill_depth_line(filtered: pd.DataFrame) -> str:
    if "skills" not in filtered.columns or len(filtered) < MIN_SALARY_SAMPLE:
        return ""
    sizes = filtered["skills"].map(lambda value: len(_skill_list(value)))
    empty = (sizes == 0).mean()
    listed = sizes[sizes > 0]
    if listed.empty:
        return ""
    text = f"Mỗi tin có ghi kỹ năng nêu trung bình {listed.mean():.1f} kỹ năng"
    if empty >= 0.05:
        text += f"; {empty:.0%} tin không ghi kỹ năng nào nên tỷ lệ ở trên tính cả các tin này"
    return text + "."


def _de_skill_shares(rows: pd.DataFrame) -> pd.Series:
    """Share of jobs mentioning each technical skill."""
    if rows.empty:
        return pd.Series(dtype=float)
    exploded = (
        rows.assign(job_no=range(len(rows)))[["job_no", "skills"]]
        .explode("skills")
        .dropna()
    )
    exploded = exploded[
        (exploded["skills"] != "") & ~exploded["skills"].map(_is_language)
    ].drop_duplicates()
    return exploded.groupby("skills").size().sort_values(ascending=False) / len(rows)


def _year_label(rows: pd.DataFrame, year: int) -> str:
    sources = {str(name).lower() for name in rows["source_name"].unique()}
    return f"Kaggle {year}" if sources == {KAGGLE_SOURCE} else str(year)


def _de_compare_lines(
    filtered: pd.DataFrame, history: pd.DataFrame | None
) -> list[str]:
    """Compare the selected year with each other year that has enough jobs."""
    if history is None or history.empty or "market_year" not in history.columns:
        return []
    years = sorted(filtered["market_year"].dropna().astype(int).unique())
    if len(years) != 1 or len(filtered) < MIN_SALARY_SAMPLE:
        return []
    year = years[0]
    current = _de_skill_shares(filtered)
    if current.empty:
        return []
    label = _year_label(filtered, year)
    lines: list[str] = []
    crawl_vs_kaggle = both_kaggle = False
    for other in sorted(history["market_year"].dropna().astype(int).unique()):
        rows = history[history["market_year"] == other]
        if other == year or len(rows) < MIN_SALARY_SAMPLE:
            continue
        other_label = _year_label(rows, other)
        lines.append(_de_compare_one(filtered, current, label, rows, other_label))
        if label.startswith("Kaggle") != other_label.startswith("Kaggle"):
            crawl_vs_kaggle = True
        elif label.startswith("Kaggle"):
            both_kaggle = True
    if crawl_vs_kaggle:
        lines.append(
            "Kaggle là dữ liệu mô phỏng về việc làm AI/ML còn 2026 là tin crawl thật, "
            "nên chênh lệch ở trên không phải xu hướng của thị trường."
        )
    elif both_kaggle:
        lines.append(
            "Kaggle 2025 chỉ chạy đến tháng 4/2025 nên hai năm không dài bằng nhau."
        )
    return lines


def _de_compare_one(
    filtered: pd.DataFrame,
    current: pd.Series,
    label: str,
    rows: pd.DataFrame,
    other_label: str,
) -> str:
    other = _de_skill_shares(rows)
    top_now, top_other = list(current.head(5).index), list(other.head(5).index)
    shared = [name for name in top_now if name in top_other]
    text = (
        f"So với {other_label} ({len(rows):,} tin): top 5 kỹ năng trùng nhau {len(shared)}/5"
        + (f" ({_join(shared)})." if shared else ".")
    )
    names = list(dict.fromkeys([*current.head(10).index, *other.head(10).index]))
    diffs = {name: current.get(name, 0.0) - other.get(name, 0.0) for name in names}
    up = max(diffs, key=lambda name: diffs[name])
    down = min(diffs, key=lambda name: diffs[name])
    if diffs[up] >= DE_SKILL_GAP:
        text += (
            f" {up} có ở {current.get(up, 0.0):.0%} tin {label} "
            f"{_but_only(other.get(up, 0.0), other_label)}."
        )
    if diffs[down] <= -DE_SKILL_GAP:
        text += (
            f" {down} thì ngược lại, {current.get(down, 0.0):.0%} so với "
            f"{other.get(down, 0.0):.0%}."
        )
    now = filtered["salary_mid_usd"].dropna()
    before = rows["salary_mid_usd"].dropna()
    if len(now) >= MIN_SALARY_SAMPLE and len(before) >= MIN_SALARY_SAMPLE:
        text += (
            f" Median lương {usd(now.median())} ở {label}, "
            f"{usd(before.median())} ở {other_label}."
        )
    return text


def _de_company_line(filtered: pd.DataFrame, agency_pattern: str | None = None) -> str:
    if "company_name" not in filtered.columns:
        return ""
    names = _known_values(filtered, "company_name")
    if len(names) < MIN_SALARY_SAMPLE:
        return ""
    counts = names.value_counts()
    if counts.iloc[0] < 3 or (len(counts) > 1 and counts.iloc[1] == counts.iloc[0]):
        return ""
    text = (
        f"{counts.index[0]} đăng nhiều tin Data Engineer nhất ({int(counts.iloc[0])} tin), "
        f"chiếm {counts.iloc[0] / len(names):.0%} số tin có ghi tên công ty."
    )
    if agency_pattern and re.search(
        agency_pattern, str(counts.index[0]), re.IGNORECASE
    ):
        text += " Tên này giống đơn vị tuyển hộ (agency) hơn là công ty tự tuyển."
    return text


# --- Data quality -------------------------------------------------------


def quality_insights(data: pd.DataFrame) -> list[str]:
    """Per-source quality counters from mart_data_quality."""
    valid = data[data["total_jobs"] >= 10]
    if valid.empty:
        return []
    lines: list[str] = []

    ranked = valid.sort_values("salary_coverage_rate")
    low = ranked.iloc[0]
    tail_many = "nên median và mean lương của các nguồn này chỉ nói về các tin chịu công khai lương."
    tail_one = "nên median và mean lương của nguồn này chỉ nói về các tin chịu công khai lương."
    if (
        len(ranked) > 1
        and ranked.iloc[1].salary_coverage_rate - low.salary_coverage_rate < 0.01
    ):
        second = ranked.iloc[1]
        lines.append(
            f"{low.source_name} ({low.salary_coverage_rate:.1%}) và {second.source_name} "
            f"({second.salary_coverage_rate:.1%}) ghi lương ít nhất, gần như ngang nhau, "
            + tail_many
        )
    else:
        lines.append(
            f"{low.source_name} ghi lương ít nhất ({low.salary_coverage_rate:.1%}), "
            + tail_one
        )

    skills_low = valid.loc[valid["skills_coverage_rate"].idxmin()]  # type: ignore
    skills_high = valid.loc[valid["skills_coverage_rate"].idxmax()]  # type: ignore
    lines.append(
        f"{skills_low.source_name} có ít tin ghi kỹ năng nhất ({_floor_pct(skills_low.skills_coverage_rate)}), "
        "nên phân tích kỹ năng theo nguồn này kém chắc hơn."
    )
    if skills_high.source_name != skills_low.source_name:
        lines.append(
            f"{skills_high.source_name} ghi kỹ năng ở {_floor_pct(skills_high.skills_coverage_rate)} số tin "
            f"nhưng chỉ {skills_high.salary_coverage_rate:.1%} tin ghi lương: mỗi nguồn mạnh một mảng riêng."
        )

    lines.append(_rejected_line(data))
    share_line = _quality_estimated_share_line(valid)
    only_source = _estimated_sources(valid)
    single_owner = len(only_source) == 1 and only_source == _estimated_sources(data)
    if not (share_line and single_owner):
        lines.append(_estimated_dates_line(data))
    lines.append(_quality_totals_line(data, valid))
    lines.append(_quality_missing_fields_line(valid))
    lines.append(share_line)
    lines.append(_quality_volume_line(data))
    return _clean(lines)


def _quality_totals_line(data: pd.DataFrame, valid: pd.DataFrame) -> str:
    total = valid["total_jobs"].sum()
    if not total or "jobs_with_salary" not in valid.columns:
        return ""
    text = f"Gộp các nguồn đủ dữ liệu: {valid['jobs_with_salary'].sum() / total:.1%} tin ghi lương"
    if "jobs_without_skills" in valid.columns:
        text += (
            f", {1 - valid['jobs_without_skills'].sum() / total:.1%} tin có ghi kỹ năng"
        )
    return text + f" (trên {int(total):,} tin)."


def _quality_missing_fields_line(valid: pd.DataFrame) -> str:
    parts = []
    for column, label in [
        ("jobs_missing_company", "tên công ty"),
        ("jobs_missing_location", "địa điểm"),
    ]:
        if column not in valid.columns:
            continue
        rate = valid[column] / valid["total_jobs"]
        if valid[column].sum() == 0:
            parts.append(f"không tin nào thiếu {label}")
            continue
        worst = valid.loc[rate.idxmax()]  # type: ignore
        parts.append(f"thiếu {label} cao nhất ở {worst.source_name} ({rate.max():.1%})")
    if not parts:
        return ""
    return "Về các trường cơ bản: " + "; ".join(parts) + "."


def _estimated_sources(frame: pd.DataFrame) -> list[str]:
    if "jobs_estimated_posted_date" not in frame.columns:
        return []
    return sorted(
        str(name)
        for name in frame.loc[frame["jobs_estimated_posted_date"] > 0, "source_name"]
    )


def _quality_estimated_share_line(valid: pd.DataFrame) -> str:
    if "jobs_estimated_posted_date" not in valid.columns:
        return ""
    total = valid["total_jobs"].sum()
    estimated = valid["jobs_estimated_posted_date"].sum()
    if not total or not estimated:
        return ""
    sources = _estimated_sources(valid)
    origin = (
        f", toàn bộ từ {sources[0]} (lấy theo ngày crawl)" if len(sources) == 1 else ""
    )
    return (
        f"{estimated / total:.0%} tin ({int(estimated):,}/{int(total):,}) chỉ có ngày đăng ước tính{origin}, "
        "nên các tin này không xuất hiện trong biểu đồ theo tháng và các phân tích theo thời gian chỉ dùng được phần còn lại."
    )


def _quality_volume_line(data: pd.DataFrame) -> str:
    total = data["total_jobs"].sum()
    if not total:
        return ""
    small = data[data["total_jobs"] < 10]
    top = data.loc[data["total_jobs"].idxmax()]  # type: ignore
    text = f"{top.source_name} chiếm {top.total_jobs / total:.0%} số tin trong {len(data)} nguồn"
    if not small.empty:
        text += f"; {_join([str(n) for n in small['source_name']])} dưới 10 tin nên không được đem ra so sánh"
    return text + "."


def _floor_pct(rate) -> str:
    if pd.isna(rate):
        return "—"
    return f"{math.floor(float(rate) * 1000 + 1e-9) / 10:.1f}%"


def _rejected_line(data: pd.DataFrame) -> str:
    def total(column: str) -> int:
        return int(data[column].sum()) if column in data.columns else 0

    parts = []
    for column, text in [
        ("jobs_with_invalid_salary", "lương không hợp lệ"),
        ("jobs_missing_posted_date", "thiếu ngày đăng"),
        ("jobs_outside_crawl_year", "có năm đăng ngoài 2026"),
    ]:
        if count := total(column):
            parts.append(f"{count:,} tin {text}")
    text = ""
    if parts:
        text = f"{_join(parts)} đã bị loại khỏi Gold và không tính vào tổng số tin."
    missing = [
        f"{count:,} tin thiếu {label}"
        for column, label in [
            ("jobs_missing_company", "tên công ty"),
            ("jobs_missing_location", "địa điểm"),
        ]
        if (count := total(column))
    ]
    if missing:
        text = (text + " " if text else "") + f"Ngoài ra có {_join(missing)}."
    return text


def _estimated_dates_line(data: pd.DataFrame) -> str:
    if "jobs_estimated_posted_date" not in data.columns:
        return ""
    est = data[data["jobs_estimated_posted_date"] > 0].sort_values(
        "jobs_estimated_posted_date", ascending=False
    )
    if est.empty:
        return ""
    top = est.iloc[0]
    return (
        f"{top.source_name} có {int(top.jobs_estimated_posted_date):,} tin chỉ có ngày ước tính (lấy theo ngày crawl), "
        "nên các tin này không xuất hiện trong biểu đồ theo tháng."
    )
