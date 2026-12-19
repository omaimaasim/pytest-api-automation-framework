"""Executive (manager-level) summary of a test run.

Allure is the engineer's report: every request and step. This module produces the
one-page view a lead or manager needs: a release verdict, headline numbers,
quality per area, what needs attention and why, known bugs, and slow spots.

Outputs (written once per run, by the controller process):
* ``executive-summary.html``: self-contained page, light and dark mode
* ``summary.md``: the same content for the GitHub Actions job summary / PRs
* ``summary.json``: machine-readable, for trends or dashboards
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

# Areas shown in "Quality by area", in display order: (marker, label, what it proves).
AREAS: list[tuple[str, str, str]] = [
    ("smoke", "Smoke", "critical paths work"),
    ("auth", "Auth & access control", "401/403, tokens, roles, IDOR"),
    ("security", "Security", "OWASP-style checks"),
    ("contract", "Contract", "response shapes match schemas"),
    ("workflow", "Business workflows", "chained, multi-step flows"),
    ("negative", "Negative & boundaries", "invalid input is rejected correctly"),
    ("async_flow", "Async & webhooks", "202-then-poll, callbacks"),
    ("performance", "Performance SLA", "response-time thresholds"),
]
SELF_TEST_MARKER = "unit"

PRODUCT_DEFECT = "Product defect"
TEST_DEFECT = "Test defect"
ENVIRONMENT = "Environment issue"
CONFIGURATION = "Configuration / credentials"

_ENV_PATTERN = re.compile(
    r"EnvironmentUnavailableError|ConnectError|ConnectTimeout|ReadTimeout|RemoteProtocolError"
)
_CONFIG_PATTERN = re.compile(r"ConfigError|TokenExpiredError|AuthError")


@dataclass
class ResultRecord:
    nodeid: str
    outcome: str  # passed | failed | broken | skipped | xfailed | xpassed
    duration_s: float
    markers: list[str]
    tc_id: str | None = None
    category: str | None = None
    message: str = ""

    @property
    def title(self) -> str:
        return self.nodeid.split("::", 1)[-1]

    @property
    def readable_title(self) -> str:
        """``test_user_can_login[admin]`` -> ``User can login [admin]``."""
        name = self.title.rsplit("::", 1)[-1]
        base, _, param = name.partition("[")
        text = base.removeprefix("test_").replace("_", " ").strip().capitalize()
        return f"{text} [{param}" if param else text

    @property
    def module(self) -> str:
        path = self.nodeid.split("::", 1)[0]
        return path.removeprefix("tests/").removesuffix(".py")


@dataclass
class AreaStats:
    marker: str
    label: str
    proves: str
    total: int = 0
    passed: int = 0
    failed: int = 0
    other: int = 0

    @property
    def pass_rate(self) -> float:
        executed = self.passed + self.failed
        return 100.0 * self.passed / executed if executed else 0.0


@dataclass
class RunSummary:
    environment: str
    run_id: str
    faker_seed: int | None
    started_at: str
    duration_s: float
    commit: str | None
    report_url: str | None
    tests: list[ResultRecord] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------ derived numbers
    @property
    def scoped(self) -> list[ResultRecord]:
        """Tests of the APIs under test. Framework self-tests are reported separately,
        unless the run contains nothing else."""
        api = [t for t in self.tests if SELF_TEST_MARKER not in t.markers]
        return api or self.tests

    @property
    def self_tests(self) -> tuple[int, int]:
        """(passed, total) framework self-tests."""
        own = [t for t in self.tests if SELF_TEST_MARKER in t.markers]
        return sum(t.outcome == "passed" for t in own), len(own)

    @property
    def counts(self) -> Counter[str]:
        return Counter(t.outcome for t in self.scoped)

    @property
    def executed(self) -> int:
        c = self.counts
        return c["passed"] + c["failed"] + c["broken"] + c["xpassed"]

    @property
    def pass_rate(self) -> float:
        return 100.0 * self.counts["passed"] / self.executed if self.executed else 0.0

    @property
    def problems(self) -> list[ResultRecord]:
        order = {ENVIRONMENT: 0, PRODUCT_DEFECT: 1, CONFIGURATION: 2, TEST_DEFECT: 3, None: 4}
        bad = [t for t in self.tests if t.outcome in {"failed", "broken", "xpassed"}]  # all of them
        return sorted(bad, key=lambda t: (order.get(t.category, 4), t.nodeid))

    @property
    def known_bugs(self) -> list[ResultRecord]:
        return [t for t in self.scoped if t.outcome == "xfailed"]

    @property
    def requirement_ids(self) -> int:
        return len({t.tc_id for t in self.scoped if t.tc_id})

    def verdict(self) -> tuple[str, str, str]:
        """(status role, headline, explanation)."""
        cats = Counter(t.category for t in self.problems)
        if not self.tests:
            return "warning", "NO TESTS RAN", "Nothing was executed; check the selection."
        if cats[ENVIRONMENT]:
            return (
                "serious",
                "BLOCKED",
                "The environment was unavailable, so results are incomplete.",
            )
        if cats[PRODUCT_DEFECT] or self.counts["xpassed"]:
            n = cats[PRODUCT_DEFECT]
            return "critical", "NOT READY", f"{n} product defect(s) found. Review before release."
        if cats[CONFIGURATION] or cats[TEST_DEFECT]:
            return (
                "warning",
                "AT RISK",
                "No product defects, but some tests could not run correctly.",
            )
        return "good", "READY", "All executed checks passed. No new product defects."

    def areas(self) -> list[AreaStats]:
        stats = []
        for marker, label, proves in AREAS:
            area = AreaStats(marker, label, proves)
            for t in self.scoped:
                if marker in t.markers:
                    area.total += 1
                    if t.outcome == "passed":
                        area.passed += 1
                    elif t.outcome in {"failed", "broken", "xpassed"}:
                        area.failed += 1
                    else:
                        area.other += 1
            if area.total:
                stats.append(area)
        return stats

    def modules(self) -> list[tuple[str, int, int, int]]:
        """(module, total, passed, problems) per test file."""
        rows: dict[str, list[int]] = {}
        for t in self.scoped:
            row = rows.setdefault(t.module, [0, 0, 0])
            row[0] += 1
            row[1] += t.outcome == "passed"
            row[2] += t.outcome in {"failed", "broken", "xpassed"}
        return sorted(((m, *r) for m, r in rows.items()), key=lambda r: (-r[3], r[0]))  # type: ignore[misc]

    def slowest(self, n: int = 5) -> list[ResultRecord]:
        return sorted(self.scoped, key=lambda t: t.duration_s, reverse=True)[:n]

    def to_json(self) -> str:
        data = asdict(self)
        data["verdict"] = self.verdict()[1]
        data["counts"] = dict(self.counts)
        data["pass_rate"] = round(self.pass_rate, 2)
        return json.dumps(data, indent=2)


def classify(outcome: str, when: str, longrepr: str) -> str | None:
    """Failure category for a failed/broken result (``None`` for others)."""
    if outcome not in {"failed", "broken"}:
        return None
    if _ENV_PATTERN.search(longrepr):
        return ENVIRONMENT
    if _CONFIG_PATTERN.search(longrepr):
        return CONFIGURATION
    if outcome == "failed" and when == "call":
        return PRODUCT_DEFECT
    return TEST_DEFECT


def short_message(longrepr: str, limit: int = 220) -> str:
    """First meaningful error line of a failure (``E   ...`` lines in pytest output)."""
    for line in longrepr.splitlines():
        stripped = line.strip()
        if stripped.startswith("E "):
            text = stripped[1:].strip()
            return text if len(text) <= limit else text[: limit - 1] + "…"
    last = longrepr.strip().splitlines()[-1] if longrepr.strip() else ""
    return last[:limit]


def _fmt_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes}m {secs:02d}s"


# ---------------------------------------------------------------------- markdown
def render_markdown(s: RunSummary) -> str:
    role, headline, why = s.verdict()
    icon = {"good": "✅", "warning": "⚠️", "serious": "⛔", "critical": "❌"}[role]
    c = s.counts
    lines = [
        f"## {icon} Test run verdict: **{headline}**",
        "",
        why,
        "",
        "| Pass rate | Executed | Passed | Product defects | Test / config issues | Known bugs | Duration |",
        "|---|---|---|---|---|---|---|",
        (
            f"| **{s.pass_rate:.1f}%** | {s.executed} | {c['passed']} | "
            f"{sum(t.category == PRODUCT_DEFECT for t in s.problems)} | "
            f"{sum(t.category in {TEST_DEFECT, CONFIGURATION} for t in s.problems)} | "
            f"{c['xfailed']} | {_fmt_duration(s.duration_s)} |"
        ),
        "",
        "### Quality by area",
        "",
        "| Area | What it proves | Tests | Passed | Problems | Pass rate |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {a.label} | {a.proves} | {a.total} | {a.passed} | {a.failed} | {a.pass_rate:.0f}% |"
        for a in s.areas()
    ]
    if s.problems:
        lines += ["", "### Needs attention", "", "| Category | Test | Reason |", "|---|---|---|"]
        lines += [
            f"| {t.category} | `{t.tc_id or ''}` {t.readable_title} | {t.message.replace('|', '/')} |"
            for t in s.problems
        ]
    if s.known_bugs:
        lines += ["", "### Known product bugs (tracked, expected to fail)", ""]
        lines += [f"- `{t.tc_id or ''}` {t.readable_title}: {t.message}" for t in s.known_bugs]
    if s.orphans:
        lines += ["", "### Test data that could not be cleaned up", ""]
        lines += [f"- {o}" for o in s.orphans]
    own_passed, own_total = s.self_tests
    if own_total and len(s.scoped) != len(s.tests):
        lines += ["", f"Framework self-tests: {own_passed}/{own_total} passed."]
    footer = f"Env `{s.environment}` · run `{s.run_id}` · seed `{s.faker_seed}`"
    if s.commit:
        footer += f" · commit `{s.commit[:7]}`"
    if s.report_url:
        footer += f" · [Full Allure report]({s.report_url})"
    lines += ["", footer, ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------- html
_CSS = """
.viz-root{color-scheme:light;--surface-0:#f6f6f4;--surface-1:#ffffff;--border:#e3e3e0;
--text-primary:#191919;--text-secondary:#666666;--good:#0aac23;--warning:#fbb315;
--serious:#f18a59;--critical:#dc3c3d;--good-text:#006c10;--critical-text:#b3261e;--neutral:#c9c9c6;
--accent:#257de0}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-0:#111111;--surface-1:#191919;--border:#2e2e2e;--text-primary:#efefef;--text-secondary:#9c9c9c;
--good-text:#4cd964;--critical-text:#ff8a80;--neutral:#4a4a4a;--accent:#338ced}}
*{box-sizing:border-box}body{margin:0}
.viz-root{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
background:var(--surface-0);color:var(--text-primary);min-height:100vh;padding:32px 20px}
.page{max-width:1080px;margin:0 auto}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:0 0 12px}
.muted{color:var(--text-secondary)}.small{font-size:13px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:20px 22px;margin-top:16px}
.header{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-start}
.verdict{display:flex;gap:16px;align-items:center}
.badge{display:inline-flex;align-items:center;gap:8px;font-weight:700;font-size:20px;padding:8px 16px;
border-radius:10px;border:2px solid currentColor;white-space:nowrap}
.badge .dot{width:12px;height:12px;border-radius:50%;background:currentColor}
.role-good{color:var(--good-text)}.role-critical{color:var(--critical-text)}
.role-warning,.role-serious{color:var(--text-primary)}
.role-warning .dot{background:var(--warning)}.role-serious .dot{background:var(--serious)}
.tiles{display:grid;grid-template-columns:repeat(6,1fr);gap:12px}
@media (max-width:980px){.tiles{grid-template-columns:repeat(3,1fr)}}
@media (max-width:520px){.tiles{grid-template-columns:repeat(2,1fr)}}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.tile .label{font-size:13px;color:var(--text-secondary)}.tile .value{font-size:26px;font-weight:700;line-height:1.25;white-space:nowrap;font-variant-numeric:tabular-nums}
.tile .sub{font-size:12px;color:var(--text-secondary)}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font-weight:600;color:var(--text-secondary);font-size:12px;text-transform:uppercase;
letter-spacing:.04em;padding:8px 10px;border-bottom:1px solid var(--border)}
td{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:middle}
tr:last-child td{border-bottom:none}td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.bar{display:flex;gap:2px;height:10px;min-width:90px;border-radius:4px;overflow:hidden;background:transparent}
.bar span{display:block;height:100%}.bar .p{background:var(--good)}.bar .f{background:var(--critical)}
.bar .o{background:var(--neutral)}
.legend{display:flex;gap:16px;font-size:12px;color:var(--text-secondary);margin:-4px 0 10px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.pill{display:inline-block;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;
border:1px solid var(--border);white-space:nowrap}
.pill::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;
vertical-align:0}
.cat-product::before{background:var(--critical)}.cat-env::before{background:var(--serious)}
.cat-config::before,.cat-test::before{background:var(--warning)}.cat-bug::before{background:var(--neutral)}
code{white-space:nowrap;font:12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--surface-0);padding:1px 5px;
border-radius:4px}
.ok{color:var(--good-text);font-weight:600}
a{color:var(--accent)}
.card{overflow-x:auto}
"""


def _e(text: object) -> str:
    return html.escape(str(text))


def _bar(passed: int, failed: int, other: int, total: int, label: str) -> str:
    if not total:
        return ""
    parts = []
    for cls, n, name in (
        ("p", passed, "passed"),
        ("f", failed, "problems"),
        ("o", other, "skipped / known bugs"),
    ):
        if n:
            parts.append(
                f'<span class="{cls}" style="flex:{n}" title="{_e(label)}: {n} {name}"></span>'
            )
    return f'<div class="bar" role="img" aria-label="{_e(label)}: {passed} passed, {failed} problems">{"".join(parts)}</div>'


def _category_class(category: str | None) -> str:
    return {
        PRODUCT_DEFECT: "cat-product",
        ENVIRONMENT: "cat-env",
        CONFIGURATION: "cat-config",
        TEST_DEFECT: "cat-test",
    }.get(category or "", "cat-bug")


def render_html(s: RunSummary) -> str:
    role, headline, why = s.verdict()
    c = s.counts
    product = sum(t.category == PRODUCT_DEFECT for t in s.problems)
    other_issues = len(s.problems) - product
    started = s.started_at.replace("T", " ")[:16] + " UTC"

    tiles = [
        ("Pass rate", f"{s.pass_rate:.1f}%", f"{c['passed']} of {s.executed} executed"),
        ("Product defects", str(product), "assertions that failed"),
        ("Test / env issues", str(other_issues), "could not run correctly"),
        ("Known bugs", str(c["xfailed"]), "tracked, expected to fail"),
        ("Test cases covered", str(s.requirement_ids), "traceable test-case IDs"),
    ]
    own_passed, own_total = s.self_tests
    if own_total and len(s.scoped) != len(s.tests):
        tiles.append(
            ("Framework self-tests", f"{own_passed}/{own_total}", "the tooling itself works")
        )
    tiles_html = "".join(
        f'<div class="tile"><div class="label">{_e(k)}</div><div class="value">{_e(v)}</div>'
        f'<div class="sub">{_e(sub)}</div></div>'
        for k, v, sub in tiles
    )

    area_rows = "".join(
        f"<tr><td><strong>{_e(a.label)}</strong><div class='muted small'>{_e(a.proves)}</div></td>"
        f"<td class='num'>{a.total}</td><td class='num'>{a.passed}</td><td class='num'>{a.failed}</td>"
        f"<td class='num'>{a.pass_rate:.0f}%</td><td>{_bar(a.passed, a.failed, a.other, a.total, a.label)}</td></tr>"
        for a in s.areas()
    )

    if s.problems:
        attention = "".join(
            f"<tr><td><span class='pill {_category_class(t.category)}'>{_e(t.category or 'Unexpected pass')}</span></td>"
            f"<td><code>{_e(t.tc_id or '-')}</code></td><td>{_e(t.readable_title)}<div class='muted small'>{_e(t.module)}</div></td>"
            f"<td class='small'>{_e(t.message)}</td></tr>"
            for t in s.problems
        )
        attention_html = (
            "<table><thead><tr><th>Category</th><th>ID</th><th>Test</th><th>Reason</th></tr></thead>"
            f"<tbody>{attention}</tbody></table>"
        )
    else:
        attention_html = "<p class='ok'>✔ Nothing needs attention: no failures in this run.</p>"

    bugs_html = (
        "<table><thead><tr><th>ID</th><th>Test</th><th>Bug</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td><code>{_e(t.tc_id or '-')}</code></td><td>{_e(t.readable_title)}</td><td class='small'>{_e(t.message)}</td></tr>"
            for t in s.known_bugs
        )
        + "</tbody></table>"
        if s.known_bugs
        else "<p class='muted'>No known product bugs are being tracked.</p>"
    )

    module_rows = "".join(
        f"<tr><td><code>{_e(m)}</code></td><td class='num'>{total}</td><td class='num'>{passed}</td>"
        f"<td class='num'>{bad}</td><td>{_bar(passed, bad, total - passed - bad, total, m)}</td></tr>"
        for m, total, passed, bad in s.modules()
    )
    slow_rows = "".join(
        f"<tr><td>{_e(t.readable_title)}<div class='muted small'>{_e(t.module)}</div></td>"
        f"<td class='num'>{t.duration_s:.2f}s</td></tr>"
        for t in s.slowest()
    )
    orphan_html = (
        "<div class='card'><h2>Test data that could not be cleaned up</h2><ul>"
        + "".join(f"<li>{_e(o)}</li>" for o in s.orphans)
        + "</ul></div>"
        if s.orphans
        else ""
    )
    report_link = (
        f"<a href='{_e(s.report_url)}'>Open the full Allure report →</a>" if s.report_url else ""
    )
    commit = f" · commit <code>{_e(s.commit[:7])}</code>" if s.commit else ""
    legend = (
        "<div class='legend'><span><i style='background:var(--good)'></i>Passed</span>"
        "<span><i style='background:var(--critical)'></i>Problems</span>"
        "<span><i style='background:var(--neutral)'></i>Skipped / known bugs</span></div>"
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Test run summary · {_e(headline)}</title><style>{_CSS}</style></head>
<body><div class="viz-root"><div class="page">
<div class="header"><div><h1>API test run: executive summary</h1>
<div class="muted small">Environment <code>{_e(s.environment)}</code> · {_e(started)} · run <code>{_e(s.run_id)}</code>
· data seed <code>{_e(s.faker_seed)}</code>{commit}
· {len(s.tests)} tests in {_e(_fmt_duration(s.duration_s))}</div></div><div class="small">{report_link}</div></div>

<div class="card verdict"><span class="badge role-{role}"><span class="dot"></span>{_e(headline)}</span>
<div><strong>Release verdict.</strong> {_e(why)}</div></div>

<div class="tiles" style="margin-top:16px">{tiles_html}</div>

<div class="card"><h2>Quality by area</h2>{legend}
<table><thead><tr><th>Area</th><th class="num">Tests</th><th class="num">Passed</th><th class="num">Problems</th>
<th class="num">Pass rate</th><th>Distribution</th></tr></thead><tbody>{area_rows}</tbody></table>
<p class="muted small">A test can belong to more than one area (for example a smoke test that is also an auth test).</p></div>

<div class="card"><h2>Needs attention</h2>{attention_html}</div>
<div class="card"><h2>Known product bugs</h2>{bugs_html}</div>
{orphan_html}
<div class="card"><h2>Results by test module</h2>{legend}<table><thead><tr><th>Module</th><th class="num">Tests</th>
<th class="num">Passed</th><th class="num">Problems</th><th>Distribution</th></tr></thead><tbody>{module_rows}</tbody></table></div>
<div class="card"><h2>Slowest tests</h2><p class="muted small" style="margin-top:-6px">Where run time goes; candidates for optimisation.</p>
<table><thead><tr><th>Test</th><th class="num">Time</th></tr></thead><tbody>{slow_rows}</tbody></table></div>

<p class="muted small" style="margin-top:16px">How to read this: <strong>Product defect</strong> = the API did not
behave as required. <strong>Test defect</strong> = the test code failed. <strong>Environment issue</strong> = the service
or network was unavailable. <strong>Configuration / credentials</strong> = a missing setting or expired token. Generated
{_e(datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"))}.</p>
</div></div></body></html>
"""


def write_outputs(summary: RunSummary, directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "html": directory / "executive-summary.html",
        "markdown": directory / "summary.md",
        "json": directory / "summary.json",
    }
    paths["html"].write_text(render_html(summary), encoding="utf-8")
    paths["markdown"].write_text(render_markdown(summary), encoding="utf-8")
    paths["json"].write_text(summary.to_json(), encoding="utf-8")
    return paths
