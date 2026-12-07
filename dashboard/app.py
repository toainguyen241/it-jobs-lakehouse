import html
import json
import logging
import math
import os
import textwrap

import insights
import pandas as pd
import plotly.express as px  # type: ignore
import queries
import streamlit as st  # type: ignore
from sqlalchemy import URL, create_engine

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="IT Jobs Market Dashboard",
    page_icon="📊",
    layout="wide",
)

st.markdown(
    """
    <style>
    .block-container {
        max-width: 1600px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #111827 0%, #0f172a 100%);
        border-right: 1px solid #263247;
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
        color: #94a3b8;
    }
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, #172033 0%, #131c2d 100%);
        border: 1px solid #334155;
        border-top: 3px solid #38bdf8;
        padding: 1rem 1.1rem;
        border-radius: .85rem;
        min-height: 118px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, .16);
    }
    [data-testid="stMetric"] * {color: #f8fafc !important;}
    [data-testid="stMetricValue"] {font-size: 1.8rem; font-weight: 700;}
    [data-testid="stPlotlyChart"] {
        background: rgba(15, 23, 42, .55);
        border: 1px solid #263247;
        border-radius: .85rem;
        padding: .35rem;
    }
    div[data-testid="stDataFrame"] {
        border: 1px solid #334155;
        border-radius: .75rem;
        overflow: hidden;
    }
    h1 {letter-spacing: -.035em;}
    h2, h3 {letter-spacing: -.02em;}
    </style>
    <style>
    .dashboard-subtitle {
        color: #94a3b8;
        font-size: 1rem;
        margin-top: -.5rem;
        margin-bottom: 1.5rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

COLORS = {
    "kaggle": "#20BEFF",
    "itviec": "#E54848",
    "topdev": "#F59E0B",
    "topcv": "#00B14F",
    "indeed": "#2164F3",
    "weworkremotely": "#8B5CF6",
    "remoteok": "#EC4899",
}

AGENCY_PATTERN = (
    r"recruit|headhunt|staffing|manpower|nh[âa]n l[ựu]c|tuy[ểe]n d[ụu]ng|"
    r"vi[ệe]c [oơ]i|nh[âa]n s[ựu]|k[ếe]t n[ốo]i nh[âa]n"
)


MARKET_COLORS = {
    "Vietnam": "#FDE047",
    "International": "#2DD4BF",
    "Unknown": "#94A3B8",
}

WORK_COLORS = {
    "Remote": "#A3E635",
    "Hybrid": "#D6A56B",
    "On-site": "#E2E8F0",
    "Unknown": "#64748B",
}


@st.cache_resource
def get_engine():

    supabase_url = os.getenv("SUPABASE_DB_URL")

    if supabase_url:
        return create_engine(
            supabase_url,
            pool_pre_ping=True,
        )

    required = ["POSTGRES_USER", "POSTGRES_PASSWORD"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            f"Missing database environment variables: {', '.join(missing)}"
        )

    url = URL.create(
        "postgresql+psycopg2",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "it_jobs_dw"),
    )
    return create_engine(url, pool_pre_ping=True)


@st.cache_data(ttl=300, show_spinner=False)
def load_data(sql: str) -> pd.DataFrame:
    return pd.read_sql_query(sql, get_engine())


def numeric(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    result = frame.copy()
    for column in columns:
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    return result


def money(value) -> str:
    return "—" if pd.isna(value) else f"${value:,.0f}"


def coverage_pct(rate) -> str:
    if pd.isna(rate):
        return "—"
    return f"{math.floor(float(rate) * 1000 + 1e-9) / 10:.1f}%"


def display_table(frame: pd.DataFrame, *, floor_rates: bool = False) -> pd.DataFrame:
    result = frame.drop(
        columns=["company_sk", "company_group_key"], errors="ignore"
    ).copy()
    for column in result.columns:
        if column.endswith("_usd"):
            result[column] = result[column].map(money)
        elif column.endswith("_rate") or "_share" in column:
            result[column] = result[column].map(
                coverage_pct
                if floor_rates
                else lambda v: "—" if pd.isna(v) else f"{v:.1%}"
            )
        elif result[column].dtype == object:
            result[column] = result[column].fillna("—")
    return result


def add_sample_size_ticks(
    fig, frame: pd.DataFrame, *, category: str, value: str
) -> None:
    counts = frame.groupby(category)[value].count()
    names = list(frame[category].drop_duplicates())
    fig.update_xaxes(
        tickmode="array",
        tickvals=names,
        ticktext=[f"{name}<br>n={int(counts[name]):,}" for name in names],
    )


def thin_single_category_bars(fig) -> None:

    bars = [trace for trace in fig.data if trace.type == "bar"]
    if not bars or (len(bars) > 1 and fig.layout.barmode == "group"):
        return
    axis = "y" if bars[0].orientation == "h" else "x"
    categories = {
        str(value)
        for trace in bars
        for value in (trace[axis] if trace[axis] is not None else [])
    }
    if len(categories) == 1:
        fig.update_traces(width=0.18, selector={"type": "bar"})


def median_order(frame: pd.DataFrame, category: str, value: str) -> list:

    return list(
        frame.groupby(category)[value].median().sort_values(ascending=False).index
    )


def render_chart(fig, *, height: int | None = None) -> None:
    thin_single_category_bars(fig)
    if height is not None:
        fig.update_layout(height=height)
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, Segoe UI, sans-serif", "size": 13, "color": "#cbd5e1"},
        title={"font": {"size": 18, "color": "#f8fafc"}, "x": 0.01, "xanchor": "left"},
        legend={"font": {"size": 12}, "title": {"font": {"size": 12}}},
        hoverlabel={"bgcolor": "#111827", "font": {"size": 13, "color": "#f8fafc"}},
    )
    if fig.layout.showlegend is not False and len(fig.data) == 1:
        fig.update_layout(showlegend=False)
    elif fig.layout.showlegend is not False and len(fig.data) > 1:
        fig.update_layout(
            legend={
                "orientation": "h",
                "yanchor": "top",
                "y": -0.2,
                "xanchor": "center",
                "x": 0.5,
            },
            margin={"b": 110},
        )
    fig.update_xaxes(
        gridcolor="rgba(148,163,184,.16)", zerolinecolor="rgba(148,163,184,.25)"
    )
    fig.update_yaxes(
        gridcolor="rgba(148,163,184,.16)", zerolinecolor="rgba(148,163,184,.25)"
    )
    st.plotly_chart(
        fig,
        width="stretch",
        config={"displaylogo": False, "responsive": True},
    )


def format_horizontal_bar_axis(fig, labels, *, wrap_width: int = 46):
    """Giữ cho mọi nhãn trên trục y dạng phân loại đều hiển thị, kể cả những nhãn có tên dài."""
    raw_labels = [str(label) for label in labels if pd.notna(label)]
    wrapped_labels = [
        "<br>".join(
            html.escape(line)
            for line in textwrap.wrap(
                label,
                width=wrap_width,
                break_long_words=False,
                break_on_hyphens=False,
            )
        )
        for label in raw_labels
    ]
    label_line_count = sum(max(1, label.count("<br>") + 1) for label in wrapped_labels)

    fig.update_layout(
        height=max(420, 130 + label_line_count * 24),
        margin={"l": 20, "r": 20, "t": 70, "b": 50},
    )
    fig.update_yaxes(
        automargin=True,
        tickmode="array",
        tickvals=raw_labels,
        ticktext=wrapped_labels,
        ticklabeloverflow="allow",
    )
    return fig


SALARY_LOG_TICKS = [
    1_000,
    2_000,
    5_000,
    10_000,
    20_000,
    50_000,
    100_000,
    200_000,
    500_000,
]


def format_salary_log_axis(fig) -> None:
    fig.update_yaxes(
        tickmode="array",
        tickvals=SALARY_LOG_TICKS,
        ticktext=[f"${tick:,.0f}" for tick in SALARY_LOG_TICKS],
    )


def filter_market_year_and_sources(
    data: pd.DataFrame, *, key_prefix: str
) -> pd.DataFrame:
    years = sorted(data["market_year"].dropna().astype(int).unique())
    if not years:
        return data.iloc[0:0]

    year = st.selectbox(
        "Market year",
        years,
        index=len(years) - 1,
        key=f"{key_prefix}_year",
    )
    st.caption(
        "Phạm vi: các tin tuyển dụng thu thập trong năm 2026. Kaggle (historical 2024–04/2025)."
    )
    yearly = data[data["market_year"] == year]
    sources = sorted(yearly["source_name"].dropna().unique())
    selected_sources = st.multiselect(
        "Sources",
        sources,
        default=sources,
        key=f"{key_prefix}_sources",
    )
    return yearly[yearly["source_name"].isin(selected_sources)]


def weighted_average(frame: pd.DataFrame, value: str, weight: str):
    valid = frame[value].notna() & frame[weight].notna() & (frame[weight] > 0)  # type: ignore
    if not valid.any():
        return None
    return (frame.loc[valid, value] * frame.loc[valid, weight]).sum() / frame.loc[
        valid, weight
    ].sum()


def show_insights(insights: list[str]) -> None:
    clean_insights = [insight for insight in insights if insight]
    if not clean_insights:
        return
    with st.container(border=True):
        st.markdown("#### Phân tích nhanh")
        for insight in clean_insights:
            st.markdown(f"- {insight}".replace("$", "\\$"))


def show_empty_state(message: str) -> None:
    """Hiển thị thông báo trạng thái trống khi kho dữ liệu mới chưa có bản ghi nào."""
    st.info(message)


# --- Insight sentences ------------------------------------------------
# Văn bản insight động theo số liệu thực tế để tránh sai lệch thông tin.


def overview_page():
    kpis = numeric(
        load_data(queries.OVERVIEW_KPIS),
        [
            "total_jobs",
            "source_count",
            "company_count",
            "location_count",
            "jobs_with_salary",
        ],
    ).iloc[0]
    country = numeric(
        load_data(queries.JOBS_BY_COUNTRY), ["total_jobs", "salary_coverage_rate"]
    )
    salary = numeric(
        load_data(queries.SALARY_BY_SOURCE),
        [
            "total_jobs",
            "jobs_with_salary",
            "avg_salary_usd",
            "median_salary_usd",
            "salary_coverage_rate",
        ],
    )
    hot = numeric(load_data(queries.HOT_SKILLS), ["job_count"])

    st.subheader("Market overview")
    st.caption("Phạm vi: Tin tuyển dụng thu thập trong năm 2026.")
    last_crawled = pd.to_datetime(kpis.last_crawled_at, errors="coerce")
    latest_posted = pd.to_datetime(kpis.latest_posted_date, errors="coerce")
    freshness_parts = []
    if pd.notna(last_crawled):
        freshness_parts.append(f"Last crawled: {last_crawled:%d %b %Y, %H:%M UTC}")
    if pd.notna(latest_posted):
        freshness_parts.append(f"Latest posting: {latest_posted:%d %b %Y}")
    if freshness_parts:
        st.caption("  ·  ".join(freshness_parts))

    cols = st.columns(5)
    cols[0].metric("Jobs", f"{int(kpis.total_jobs):,}")
    cols[1].metric("Sources", f"{int(kpis.source_count):,}")
    cols[2].metric("Companies", f"{int(kpis.company_count):,}")
    cols[3].metric("Locations", f"{int(kpis.location_count):,}")
    coverage = kpis.jobs_with_salary / kpis.total_jobs if kpis.total_jobs else 0
    cols[4].metric("Salary coverage", f"{coverage:.1%}")

    if not kpis.total_jobs or country.empty or hot.empty:
        show_empty_state(
            "No job data is available yet. Run the ingestion and dbt pipeline, "
            "then refresh this page."
        )
        return

    show_insights(insights.overview_insights(kpis, country, salary, hot))

    left, right = st.columns(2)
    with left:
        fig = px.bar(
            country.head(12),
            x="total_jobs",
            y="country",
            orientation="h",
            title="Jobs by country",
        )
        fig.update_layout(
            yaxis={"categoryorder": "total ascending"},
            xaxis_title="Jobs",
            yaxis_title=None,
        )
        format_horizontal_bar_axis(fig, country.head(12)["country"])
        render_chart(fig, height=440)
    with right:
        median_salary = salary[salary["median_salary_usd"].notna()]
        median_salary = median_salary.sort_values("median_salary_usd", ascending=False)
        median_salary = median_salary.assign(
            bar_label=median_salary.apply(
                lambda row: (
                    f"${row['median_salary_usd']:,.0f}<br>n={row['jobs_with_salary']:,}"
                ),
                axis=1,
            )
        )
        fig = px.bar(
            median_salary,
            x="source_name",
            y="median_salary_usd",
            color="source_name",
            color_discrete_map=COLORS,
            text="bar_label",
            log_y=True,
            title="Median annual salary by source (USD, log scale)",
            labels={"median_salary_usd": "USD/year (log)", "source_name": "Source"},
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        fig.update_layout(showlegend=False, margin={"r": 40})
        fig.update_xaxes(automargin=True)
        low = median_salary["median_salary_usd"].min()
        high = median_salary["median_salary_usd"].max()
        ticks = [
            value
            for value in (5_000, 10_000, 20_000, 50_000, 100_000, 200_000, 500_000)
            if low / 2 <= value <= high * 2
        ]
        fig.update_yaxes(
            tickvals=ticks,
            ticktext=[f"${value // 1000}k" for value in ticks],
            minor={"showgrid": False, "ticks": ""},
            range=[math.log10(low / 2), math.log10(high * 1.8)],
        )
        render_chart(fig, height=440)

    hot_chart = hot.head(15).sort_values("job_count")
    fig = px.bar(
        hot_chart,
        x="job_count",
        y="skill_name",
        orientation="h",
        title="Top 15 skills — latest 30-day window",
    )
    fig.update_layout(xaxis_title="Jobs", yaxis_title=None)
    format_horizontal_bar_axis(fig, hot_chart["skill_name"])
    render_chart(fig)


def market_page():
    data = numeric(
        load_data(queries.MARKET_OVERVIEW),
        ["job_count", "company_count", "salary_disclosure_rate"],
    )
    data["posted_date"] = pd.to_datetime(data["posted_date"], errors="coerce")
    sources = sorted(data["source_name"].dropna().unique())
    selected = st.multiselect("Sources", sources, default=sources)
    filtered = data[data["source_name"].isin(selected)]

    st.subheader("Job market")
    st.caption("Phạm vi: Tin tuyển dụng thu thập trong năm 2026.")

    if filtered.empty:
        show_empty_state("No job market data is available for the selected sources.")
        return

    by_country = (
        filtered.groupby("country", dropna=False, as_index=False)["job_count"]
        .sum()
        .sort_values("job_count", ascending=False)  # type: ignore
        .head(15)
    )
    show_insights(insights.job_market_insights(filtered))
    dated = filtered[~filtered["posted_date_is_estimated"].astype(bool)]
    excluded_jobs = int(
        filtered.loc[
            filtered["posted_date_is_estimated"].astype(bool), "job_count"
        ].sum()
    )
    monthly = dated.assign(
        month=dated["posted_date"].dt.to_period("M").dt.to_timestamp()
    )
    monthly = monthly.groupby(["month", "source_name"], as_index=False)[
        "job_count"
    ].sum()
    if monthly.empty:
        st.info("Không có job nào có ngày đăng thật trong bộ lọc hiện tại.")
    else:
        fig = px.line(
            monthly,
            x="month",
            y="job_count",
            color="source_name",
            markers=True,
            color_discrete_map=COLORS,
            title="Job postings per month",
        )
        fig.update_layout(xaxis_title=None, yaxis_title="Jobs", legend_title="Source")
        fig.update_xaxes(
            range=[
                monthly["month"].min() - pd.Timedelta(days=15),
                monthly["month"].max() + pd.Timedelta(days=15),
            ]
        )
        render_chart(fig)
        last_posted = dated["posted_date"].max()
        if pd.notna(last_posted) and last_posted.day < last_posted.days_in_month:
            st.caption(
                f"Dữ liệu tháng {last_posted:%m/%Y} hiện tại mới được cập nhật đến ngày {last_posted:%d/%m}, "
                "do đó số liệu của tháng này chưa phản ánh đầy đủ cả tháng."
            )
        if excluded_jobs:
            st.caption(
                f"Có {excluded_jobs:,} tin tuyển dụng có ngày đăng ước tính "
                "được chủ động loại bỏ khỏi biểu đồ xu hướng thời gian này, nhưng vẫn được tính toán trong các biểu đồ phân tích khác."
            )

    fig = px.bar(
        by_country.sort_values("job_count"),
        x="job_count",
        y="country",
        orientation="h",
        title="Top countries",
    )
    fig.update_layout(xaxis_title="Jobs", yaxis_title=None)
    format_horizontal_bar_axis(fig, by_country.sort_values("job_count")["country"])
    render_chart(fig)


def salary_page():
    summary = numeric(
        load_data(queries.SALARY_BY_SOURCE),
        [
            "total_jobs",
            "jobs_with_salary",
            "salary_coverage_rate",
            "avg_salary_min_usd",
            "avg_salary_usd",
            "avg_salary_max_usd",
            "median_salary_usd",
        ],
    )
    detail = numeric(load_data(queries.SALARY_BENCHMARK), ["salary_mid_usd"])

    st.subheader("Salary benchmark")
    st.caption(
        "Mức lương đã được chuẩn hóa về đơn vị USD/năm. Phạm vi: Tin tuyển dụng thu thập trong năm 2026."
    )
    if summary.empty:
        show_empty_state(
            "No salary data is available yet. Run the ingestion and dbt pipeline, "
            "then refresh this page."
        )
        return

    salary_sources = summary[
        summary["avg_salary_usd"].notna()
        & summary["median_salary_usd"].notna()
        & (summary["jobs_with_salary"] > 0)
    ].copy()
    if salary_sources.empty:
        show_empty_state(
            "Jobs are available, but no disclosed salary observations can be "
            "benchmarked yet."
        )
        return

    show_insights(insights.salary_insights(summary, detail))
    fig = px.box(
        detail,
        x="source_name",
        y="salary_mid_usd",
        color="source_name",
        color_discrete_map=COLORS,
        category_orders={
            "source_name": median_order(detail, "source_name", "salary_mid_usd")
        },
        points=False,
        log_y=True,
        title="Salary distribution by source (log scale, sorted by median)",
    )
    fig.update_layout(xaxis_title="Source", yaxis_title="USD/year", showlegend=False)
    format_salary_log_axis(fig)
    add_sample_size_ticks(fig, detail, category="source_name", value="salary_mid_usd")
    render_chart(fig)

    display = summary.copy()
    display["salary_coverage"] = display["salary_coverage_rate"].map(
        lambda value: f"{value:.1%}"
    )
    for column in [
        "avg_salary_min_usd",
        "avg_salary_usd",
        "avg_salary_max_usd",
        "median_salary_usd",
    ]:
        display[column] = display[column].map(money)
    st.dataframe(
        display[
            [
                "source_name",
                "total_jobs",
                "jobs_with_salary",
                "salary_coverage",
                "avg_salary_usd",
                "median_salary_usd",
            ]
        ],
        width="stretch",
        hide_index=True,
    )


def skills_page():
    skills = numeric(
        load_data(queries.JOBS_BY_SKILL),
        [
            "total_jobs",
            "itviec_jobs",
            "topdev_jobs",
            "topcv_jobs",
            "indeed_jobs",
            "avg_salary_usd",
        ],
    )
    hot = numeric(
        load_data(queries.HOT_SKILLS), ["job_count", "source_count", "avg_salary_usd"]
    )

    st.subheader("Skills demand")
    if skills.empty:
        show_empty_state(
            "No skill-demand data is available yet. Run the ingestion and dbt "
            "pipeline, then refresh this page."
        )
        return

    st.caption(
        "Phạm vi: Tin tuyển dụng thu thập trong năm 2026. "
        "Bảng 30 ngày gần nhất bên dưới chỉ gồm các tin tuyển dụng có ngày đăng thật."
    )
    top_n = st.slider("Number of skills", 10, 50, 15, 5)
    top = skills.head(top_n).sort_values("total_jobs")
    show_insights(insights.skills_insights(skills, hot, top_n))
    fig = px.bar(
        top,
        x="total_jobs",
        y="skill_name",
        orientation="h",
        title="Most requested skills",
    )
    fig.update_layout(xaxis_title="Jobs", yaxis_title=None)
    format_horizontal_bar_axis(fig, top["skill_name"])
    render_chart(fig)
    st.dataframe(display_table(hot), width="stretch", hide_index=True)


def trends_page():
    data = numeric(
        load_data(queries.SKILL_TRENDS_BY_YEAR),
        [
            "market_year",
            "total_jobs",
            "overall_avg_salary_usd",
            "job_count",
            "demand_rate",
            "jobs_with_salary",
            "salary_coverage_rate",
            "avg_salary_usd",
            "median_salary_usd",
        ],
    )

    st.subheader("Skill and salary trends by year")
    st.caption(
        "Nhóm 2026 tổng hợp từ các tin tuyển dụng thu thập (crawl) thực tế trong năm 2026. "
        "Nhóm Kaggle historical dùng toàn bộ tập dữ liệu lịch sử (2024–04/2025), gộp cả hai năm. "
        "Hai nhóm (cohort) được phân tích độc lập. Nhãn năm của nhóm Kaggle ở trang này "
        "không trùng với bộ lọc Market year ở các trang khác, nơi Kaggle được tách theo năm đăng (2024 và 2025)."
    )
    tab_years = [2026, 2025]
    tabs = st.tabs(["2026 — Crawled IT sources", "Kaggle historical (2024–04/2025)"])

    for tab, year in zip(tabs, tab_years):
        with tab:
            yearly = data[data["market_year"] == year].copy()
            if yearly.empty:
                st.warning(f"No data available for {year}.")
                continue

            cols = st.columns(3)
            cols[0].metric("Jobs", f"{int(yearly.iloc[0].total_jobs):,}")
            cols[1].metric("Skills", f"{yearly.skill_name.nunique():,}")
            cols[2].metric(
                "Overall mean salary", money(yearly.iloc[0].overall_avg_salary_usd)
            )

            chart_period = (
                "Kaggle historical (2024–04/2025)" if year == 2025 else "2026"
            )
            salary = (
                yearly[yearly["median_salary_usd"].notna()]
                .nlargest(15, "job_count")
                .sort_values("median_salary_usd")
            )
            show_insights(
                insights.trends_insights(
                    yearly,
                    is_kaggle=year == 2025,
                    other=data[data["market_year"] == (2026 if year == 2025 else 2025)],
                )
            )

            demand = yearly.nlargest(15, "job_count").sort_values("job_count")
            fig = px.bar(
                demand,
                x="job_count",
                y="skill_name",
                orientation="h",
                title=f"Top skill demand — {chart_period}",
                labels={"job_count": "Jobs", "skill_name": "Skill"},
            )
            format_horizontal_bar_axis(fig, demand["skill_name"])
            render_chart(fig)

            salary = salary.assign(
                n_label=salary["jobs_with_salary"].map(lambda v: f"n={int(v):,}")  # type: ignore
            )
            fig = px.bar(
                salary,
                x="median_salary_usd",
                y="skill_name",
                orientation="h",
                text="n_label",
                title=f"Median annual salary for top-demanded skills — {chart_period}",
                labels={"median_salary_usd": "USD/year", "skill_name": "Skill"},
            )
            fig.update_traces(textposition="outside")
            format_horizontal_bar_axis(fig, salary["skill_name"])
            render_chart(fig)

            st.dataframe(
                display_table(
                    yearly[
                        [
                            "skill_name",
                            "job_count",
                            "demand_rate",
                            "jobs_with_salary",
                            "salary_coverage_rate",
                            "avg_salary_usd",
                            "median_salary_usd",
                        ]
                    ]
                ),
                width="stretch",
                hide_index=True,
            )


def companies_page():
    data = numeric(
        load_data(queries.COMPANY_HIRING),
        ["job_count", "active_location_count", "jobs_with_salary", "avg_salary_usd"],
    )
    hide_agency = st.checkbox(
        "Ẩn agency/headhunter (nhận diện theo tên công ty)",
        value=True,
        help="Heuristic theo từ khóa trong tên công ty (recruit, headhunt, nhân lực, tuyển dụng, việc ơi, ...).",
    )
    if hide_agency:
        data = data[
            ~data["company_name"].str.contains(
                AGENCY_PATTERN, case=False, regex=True, na=False
            )
        ]
    if "company_group_key" not in data.columns:
        data = data.assign(
            company_group_key=data["company_name"].str.lower().str.strip()
        )
    sources = sorted(data["source_name"].unique())
    source = st.selectbox("Source", ["All", *sources])
    filtered = data if source == "All" else data[data["source_name"] == source]
    if filtered.empty:
        st.subheader("Company hiring")
        show_empty_state("No company hiring data is available for the selected source.")
        return

    if source == "All":
        top = (
            filtered.sort_values(["source_name", "job_count"], ascending=[True, False])
            .groupby("source_name", group_keys=False)
            .head(5)
            .copy()
        )
        chart_title = "Top 5 hiring companies per source"
    else:
        top = filtered.nlargest(20, "job_count").copy()
        chart_title = f"Top hiring companies — {source}"

    top["company_label"] = top["company_name"] + " · " + top["source_name"]  # type: ignore
    top = top.sort_values("job_count")

    st.subheader("Company hiring")
    st.caption("Phạm vi: Tin tuyển dụng thu thập trong năm 2026.")
    show_insights(
        insights.company_insights(
            filtered,
            source,
            agency_pattern=AGENCY_PATTERN,
            hide_agency=hide_agency,
        )
    )
    fig = px.bar(
        top,
        x="job_count",
        y="company_label",
        orientation="h",
        color="source_name",
        color_discrete_map=COLORS,
        title=chart_title,
    )
    fig.update_layout(xaxis_title="Jobs", yaxis_title=None)
    format_horizontal_bar_axis(fig, top["company_label"])
    render_chart(fig)
    st.dataframe(display_table(filtered.head(100)), width="stretch", hide_index=True)


def domestic_international_page():
    data = numeric(
        load_data(queries.DOMESTIC_VS_INTERNATIONAL),
        [
            "market_year",
            "job_count",
            "company_count",
            "location_count",
            "country_count",
            "jobs_with_salary",
            "avg_salary_usd",
            "median_salary_usd",
            "job_share_within_source_year",
            "salary_coverage_rate",
        ],
    )

    st.subheader("Vietnam vs international jobs")
    st.caption(
        "ITviec, TopCV và TopDev đại diện cho thị trường việc làm Việt Nam. "
        "Các nguồn quốc tế (global sources) được phân loại dựa trên quốc gia của tin tuyển dụng; trong đó nguồn thu thập và năm dữ liệu luôn được giữ tách biệt."
    )
    filtered = filter_market_year_and_sources(data, key_prefix="market_scope")
    if filtered.empty:
        st.warning("No jobs match the selected filters.")
        return

    total_jobs = int(filtered["job_count"].sum())
    jobs_with_salary = int(filtered["jobs_with_salary"].sum())
    avg_salary = weighted_average(filtered, "avg_salary_usd", "jobs_with_salary")
    vietnam_jobs = int(
        filtered.loc[filtered["market_scope"] == "Vietnam", "job_count"].sum()
    )

    cols = st.columns(4)
    cols[0].metric("Jobs", f"{total_jobs:,}")
    cols[1].metric("Vietnam jobs", f"{vietnam_jobs:,}")
    cols[2].metric(
        "Salary coverage",
        f"{jobs_with_salary / total_jobs:.1%}" if total_jobs else "0.0%",
    )
    cols[3].metric("Weighted avg salary", money(avg_salary))

    scope_summary = (
        filtered.groupby("market_scope", as_index=False)
        .agg(
            job_count=("job_count", "sum"), jobs_with_salary=("jobs_with_salary", "sum")
        )
        .sort_values("job_count", ascending=False)
    )
    show_insights(insights.market_scope_insights(filtered, context=data))
    left, right = st.columns(2)
    with left:
        fig = px.bar(
            scope_summary,
            x="market_scope",
            y="job_count",
            color="market_scope",
            color_discrete_map=MARKET_COLORS,
            text_auto=",",
            title="Job volume by market",
            labels={"market_scope": "Market", "job_count": "Jobs"},
        )
        fig.update_layout(showlegend=False)
        render_chart(fig, height=440)
    with right:
        salary_rows = filtered[filtered["avg_salary_usd"].notna()]
        fig = px.bar(
            salary_rows,
            x="source_name",
            y="avg_salary_usd",
            color="market_scope",
            barmode="group",
            color_discrete_map=MARKET_COLORS,
            title="Average annual salary by source and market",
            labels={
                "source_name": "Source",
                "avg_salary_usd": "USD/year",
                "market_scope": "Market",
            },
        )
        render_chart(fig, height=440)

    by_source = (
        filtered.groupby(["source_name", "market_scope"], as_index=False)["job_count"]
        .sum()
        .sort_values("job_count")
    )  # type: ignore
    fig = px.bar(
        by_source,
        x="job_count",
        y="source_name",
        color="market_scope",
        barmode="group",
        orientation="h",
        color_discrete_map=MARKET_COLORS,
        title="Market mix by source",
        labels={"job_count": "Jobs", "source_name": "Source", "market_scope": "Market"},
    )
    format_horizontal_bar_axis(fig, by_source["source_name"].drop_duplicates())
    render_chart(fig)
    st.dataframe(display_table(filtered), width="stretch", hide_index=True)


def _parse_postgres_array_literal(inner: str) -> list[str]:
    """Parse Postgres array '{...}' into standard Python list. Resolve `split(",")` error when elements contain commas.."""
    items: list[str] = []
    current: list[str] = []
    in_quotes = False
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner):
            current.append(inner[i + 1])
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
            i += 1
            continue
        if ch == "," and not in_quotes:
            items.append("".join(current).strip())
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    items.append("".join(current).strip())
    return [item for item in items if item]


def parse_skills(value):
    if isinstance(value, list):
        return value

    if value is None or pd.isna(value):
        return []

    if isinstance(value, str):
        value = value.strip()

        if not value:
            return []

        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass

        if value.startswith("{") and value.endswith("}"):
            inner = value[1:-1].strip()
            if not inner:
                return []

            return _parse_postgres_array_literal(inner)

        return [item.strip() for item in value.split(",") if item.strip()]

    return []


def data_engineer_page():
    data = numeric(
        load_data(queries.DATA_ENGINEER_JOBS),
        [
            "market_year",
            "salary_min_usd",
            "salary_max_usd",
            "salary_mid_usd",
            "skill_count",
        ],
    )

    data["skills"] = data["skills"].map(parse_skills)

    st.subheader("Data Engineer jobs")
    st.caption(
        "Phạm vi phân tích bao gồm các tin tuyển dụng có tiêu đề chứa từ khóa 'Data Engineer' hoặc 'Data Engineering'. Người dùng có thể "
        "sử dụng bộ lọc năm (Market year) và nguồn (Sources) để tách biệt dữ liệu lịch sử từ Kaggle khỏi dữ liệu thu thập thực tế."
    )
    filtered = filter_market_year_and_sources(data, key_prefix="de_jobs")
    if filtered.empty:
        st.warning("No Data Engineer jobs match the selected filters.")
        return

    skill_rows = filtered[["job_sk", "skills"]].explode("skills")
    skill_rows = skill_rows[skill_rows["skills"].notna() & (skill_rows["skills"] != "")]
    salary_coverage = filtered["salary_mid_usd"].notna().mean()

    cols = st.columns(4)
    cols[0].metric("DE jobs", f"{len(filtered):,}")
    cols[1].metric("Sources", f"{filtered.source_name.nunique():,}")
    cols[2].metric("Salary coverage", f"{salary_coverage:.1%}")
    cols[3].metric("Median salary", money(filtered["salary_mid_usd"].median()))

    by_source = (
        filtered.groupby("source_name", as_index=False)
        .size()
        .rename(columns={"size": "job_count"})
        .sort_values("job_count")
    )
    top_skills = (
        skill_rows.groupby("skills", as_index=False)
        .agg(job_count=("job_sk", "nunique"))
        .nlargest(15, "job_count")
        .sort_values("job_count")
    )

    show_insights(
        insights.data_engineer_insights(
            filtered, history=data, agency_pattern=AGENCY_PATTERN
        )
    )

    left, right = st.columns(2)
    with left:
        fig = px.bar(
            by_source,
            x="job_count",
            y="source_name",
            orientation="h",
            color="source_name",
            color_discrete_map=COLORS,
            title="DE jobs by source",
            labels={"job_count": "Jobs", "source_name": "Source"},
        )
        fig.update_layout(showlegend=False)
        format_horizontal_bar_axis(fig, by_source["source_name"])
        render_chart(fig, height=500)
    with right:
        fig = px.bar(
            top_skills,
            x="job_count",
            y="skills",
            orientation="h",
            title="Most requested DE skills",
            labels={"job_count": "DE jobs", "skills": "Skill"},
        )
        format_horizontal_bar_axis(fig, top_skills["skills"])
        render_chart(fig, height=500)

    salary_data = filtered[filtered["salary_mid_usd"].notna()]
    if not salary_data.empty:
        fig = px.box(
            salary_data,
            x="source_name",
            y="salary_mid_usd",
            color="source_name",
            color_discrete_map=COLORS,
            category_orders={
                "source_name": median_order(
                    salary_data, "source_name", "salary_mid_usd"
                )
            },
            points=False,
            log_y=True,
            title="DE salary distribution by source (log scale, sorted by median)",
            labels={"source_name": "Source", "salary_mid_usd": "USD/year"},
        )
        fig.update_layout(showlegend=False)
        format_salary_log_axis(fig)
        add_sample_size_ticks(
            fig, salary_data, category="source_name", value="salary_mid_usd"
        )
        render_chart(fig)

    display = filtered.copy()
    display["skills"] = display["skills"].map(lambda values: ", ".join(values or []))  # type: ignore
    display["city"] = display["city"].fillna("—")
    st.dataframe(
        display_table(
            display[
                [
                    "posted_date",
                    "source_name",
                    "market_scope",
                    "job_title",
                    "company_name",
                    "city",
                    "country",
                    "employment_type",
                    "work_arrangement",
                    "experience_level",
                    "salary_mid_usd",
                    "skills",
                ]
            ]
        ),
        width="stretch",
        hide_index=True,
    )


def work_type_page():
    data = numeric(
        load_data(queries.JOBS_BY_WORK_TYPE),
        [
            "market_year",
            "job_count",
            "company_count",
            "jobs_with_salary",
            "avg_salary_usd",
            "median_salary_usd",
            "job_share_within_source_year",
            "salary_coverage_rate",
        ],
    )

    st.subheader("Employment type and work arrangement")
    st.caption(
        "Employment type (Full-time, Contract, v.v.) được tách riêng khỏi work arrangement (Remote, Hybrid, On-site)."
        " Unknown nghĩa là source không công bố rõ thông tin này."
    )
    filtered = filter_market_year_and_sources(data, key_prefix="work_type")
    if filtered.empty:
        st.warning("No jobs match the selected filters.")
        return

    total_jobs = int(filtered["job_count"].sum())
    remote_jobs = int(
        filtered.loc[filtered["work_arrangement"] == "Remote", "job_count"].sum()
    )
    hybrid_jobs = int(
        filtered.loc[filtered["work_arrangement"] == "Hybrid", "job_count"].sum()
    )
    unknown_jobs = int(
        filtered.loc[filtered["work_arrangement"] == "Unknown", "job_count"].sum()
    )

    cols = st.columns(4)
    cols[0].metric("Jobs", f"{total_jobs:,}")
    cols[1].metric("Remote", f"{remote_jobs:,}")
    cols[2].metric("Hybrid", f"{hybrid_jobs:,}")
    cols[3].metric("Unknown arrangement", f"{unknown_jobs:,}")

    employment = (
        filtered.groupby("employment_type", as_index=False)["job_count"]
        .sum()
        .sort_values("job_count", ascending=False)
    )  # type: ignore
    arrangement = (
        filtered.groupby("work_arrangement", as_index=False)["job_count"]
        .sum()
        .sort_values("job_count", ascending=False)
    )  # type: ignore

    show_insights(insights.work_type_insights(filtered))

    left, right = st.columns(2)
    with left:
        fig = px.bar(
            employment,
            x="employment_type",
            y="job_count",
            text_auto=",",
            title="Jobs by employment type",
            labels={"employment_type": "Employment type", "job_count": "Jobs"},
        )
        render_chart(fig, height=440)
    with right:
        fig = px.bar(
            arrangement,
            x="work_arrangement",
            y="job_count",
            color="work_arrangement",
            color_discrete_map=WORK_COLORS,
            text_auto=",",
            title="Jobs by work arrangement",
            labels={"work_arrangement": "Arrangement", "job_count": "Jobs"},
        )
        fig.update_layout(showlegend=False)
        render_chart(fig, height=440)

    source_arrangement = filtered.groupby(
        ["source_name", "work_arrangement"], as_index=False
    )["job_count"].sum()
    fig = px.bar(
        source_arrangement,
        x="source_name",
        y="job_count",
        color="work_arrangement",
        barmode="stack",
        color_discrete_map=WORK_COLORS,
        title="Work arrangement by source",
        labels={
            "source_name": "Source",
            "job_count": "Jobs",
            "work_arrangement": "Arrangement",
        },
    )
    render_chart(fig)
    st.dataframe(display_table(filtered), width="stretch", hide_index=True)


def quality_page():
    data = numeric(
        load_data(queries.DATA_QUALITY),
        [
            "total_jobs",
            "jobs_with_invalid_salary",
            "jobs_estimated_posted_date",
            "jobs_outside_crawl_year",
            "jobs_missing_posted_date",
            "jobs_without_skills",
            "salary_coverage_rate",
            "skills_coverage_rate",
        ],
    )
    st.subheader("Data quality")

    invalid_salary_jobs = int(data["jobs_with_invalid_salary"].sum())

    missing_company_jobs = int(data["jobs_missing_company"].sum())

    missing_location_jobs = int(data["jobs_missing_location"].sum())

    missing_posted_date_jobs = int(data["jobs_missing_posted_date"].sum())

    estimated_date_jobs = int(data["jobs_estimated_posted_date"].sum())
    outside_year_jobs = int(data["jobs_outside_crawl_year"].sum())

    cols = st.columns(7)

    cols[0].metric(
        "Total jobs",
        f"{int(data['total_jobs'].sum()):,}",
    )

    cols[1].metric(
        "Invalid salary",
        f"{invalid_salary_jobs:,}",
        help=(
            "Số dòng nằm trong rejected_jobs do mức lương không hợp lệ. "
            "Không tính trong Total jobs."
        ),
    )

    cols[2].metric(
        "Missing company",
        f"{missing_company_jobs:,}",
    )

    cols[3].metric(
        "Missing location",
        f"{missing_location_jobs:,}",
    )

    cols[4].metric(
        "Missing posted date",
        f"{missing_posted_date_jobs:,}",
        help=(
            "Job bị loại khỏi Gold vì không xác định được posted_date "
            "(không tính trong Total jobs ở trên)."
        ),
    )
    cols[5].metric(
        "Estimated posted date",
        f"{estimated_date_jobs:,}",
        help=(
            "Job có ngày đăng là giá trị thay thế (ngày crawl, ví dụ Indeed). "
            "Vẫn nằm trong Total jobs nhưng bị loại khỏi các view theo thời gian."
        ),
    )
    cols[6].metric(
        "Outside 2026",
        f"{outside_year_jobs:,}",
        help=(
            "Job crawl có năm đăng khác 2026 (ngày đăng cũ hoặc parse sai). "
            "Bị loại khỏi Gold marts, không tính trong Total jobs."
        ),
    )
    valid_volume = data[data["total_jobs"] >= 10].copy()

    if valid_volume.empty:
        show_empty_state(
            "No source has enough job volume for reliable quality comparisons yet."
        )
        if not data.empty:
            st.dataframe(
                display_table(data, floor_rates=True), width="stretch", hide_index=True
            )
        return

    show_insights(insights.quality_insights(data))

    rates = data.melt(
        id_vars=["source_name"],
        value_vars=["salary_coverage_rate", "skills_coverage_rate"],
        var_name="metric",
        value_name="coverage",
    )
    rates["metric"] = rates["metric"].map(
        {
            "salary_coverage_rate": "Salary coverage",
            "skills_coverage_rate": "Skills coverage",
        }
    )
    fig = px.bar(
        rates,
        x="source_name",
        y="coverage",
        color="metric",
        barmode="group",
        title="Coverage by source",
        labels={"metric": "Metric"},
    )
    fig.update_layout(
        xaxis_title="Source", yaxis_title="Coverage", yaxis_tickformat=".0%"
    )
    render_chart(fig)
    st.dataframe(
        display_table(data, floor_rates=True), width="stretch", hide_index=True
    )


PAGES = {
    "Overview": overview_page,
    "Job market": market_page,
    "Salary": salary_page,
    "Skills": skills_page,
    "Trends by year": trends_page,
    "Companies": companies_page,
    "Vietnam vs international": domestic_international_page,
    "Data Engineer": data_engineer_page,
    "Work type": work_type_page,
    "Data quality": quality_page,
}

PAGE_GROUPS = {
    "Overview": ["Overview"],
    "Market": ["Job market", "Vietnam vs international", "Companies", "Work type"],
    "Skills & roles": ["Skills", "Trends by year", "Data Engineer"],
    "Compensation": ["Salary"],
    "Data trust": ["Data quality"],
}
st.title("IT Jobs Market Dashboard")
st.markdown(
    '<div class="dashboard-subtitle">Hệ thống chuyển đổi tin tuyển dụng thô thành phân tích thị trường. '
    "Dữ liệu chính là tin tuyển dụng thu thập trong năm 2026; Kaggle (historical 2024–04/2025) chỉ dùng ở các trang có bộ lọc năm.</div>",
    unsafe_allow_html=True,
)

st.sidebar.title("IT Jobs")
section = st.sidebar.selectbox("Section", list(PAGE_GROUPS))
page = st.sidebar.radio("Page", PAGE_GROUPS[section], label_visibility="collapsed")
if st.sidebar.button("Refresh data"):
    load_data.clear()
    st.rerun()
st.sidebar.caption("Cached for 5 minutes · Refresh to query latest marts")

try:
    PAGES[page]()
except Exception:
    logger.exception("Dashboard page %r failed to render", page)
    st.error(
        "Dashboard hiện không tải được dữ liệu cho trang này. Vui lòng thử lại sau."
    )
    st.stop()
