#!/usr/bin/env python3
import html
import json
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
LOGIN = os.environ.get("GH_LOGIN", "kztdayo")
OUT = os.environ.get("OUT_DIR", "assets")
EXCLUDE_LANGS = {
    s.strip() for s in os.environ.get("EXCLUDE_LANGS", "HTML,CSS,Jupyter Notebook").split(",") if s.strip()
}
EXCLUDE_REPOS = {s.strip() for s in os.environ.get("EXCLUDE_REPOS", "").split(",") if s.strip()}

if not TOKEN:
    sys.exit("GH_TOKEN が未設定です")


def gql(query, variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {TOKEN}", "User-Agent": "stats-generator"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    if "errors" in data:
        sys.exit(f"GraphQL error: {data['errors']}")
    return data["data"]


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


COMMITS_Q = """
query($login:String!,$from:DateTime!,$to:DateTime!){
  user(login:$login){
    contributionsCollection(from:$from,to:$to){ totalCommitContributions }
  }
}"""


def commits_between(a, b):
    d = gql(COMMITS_Q, {"login": LOGIN, "from": iso(a), "to": iso(b)})
    return d["user"]["contributionsCollection"]["totalCommitContributions"]


def yearly_commits():
    created = gql("query($l:String!){user(login:$l){createdAt}}", {"l": LOGIN})["user"]["createdAt"]
    start_year = int(created[:4])
    now = datetime.now(timezone.utc)
    result = []
    for y in range(start_year, now.year + 1):
        a = datetime(y, 1, 1, tzinfo=timezone.utc)
        b = min(datetime(y, 12, 31, 23, 59, 59, tzinfo=timezone.utc), now)
        result.append((str(y), commits_between(a, b)))
    return result


def monthly_commits(n=12):
    now = datetime.now(timezone.utc)
    y, m = now.year, now.month
    months = []
    for _ in range(n):
        months.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    result = []
    for y, m in months:
        a = datetime(y, m, 1, tzinfo=timezone.utc)
        nxt = datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=timezone.utc)
        b = min(nxt - timedelta(seconds=1), now)
        result.append((f"{m}月", commits_between(a, b)))
    return result


REPOS_Q = """
query($login:String!,$after:String){
  user(login:$login){
    repositories(first:100, after:$after, ownerAffiliations:OWNER, isFork:false){
      pageInfo{ hasNextPage endCursor }
      nodes{
        name isPrivate
        languages(first:15, orderBy:{field:SIZE, direction:DESC}){
          edges{ size node{ name color } }
        }
      }
    }
  }
}"""


def language_totals():
    sizes = defaultdict(int)
    colors = {}
    after = None
    repo_count = private_count = 0
    while True:
        d = gql(REPOS_Q, {"login": LOGIN, "after": after})["user"]["repositories"]
        for repo in d["nodes"]:
            if repo["name"] in EXCLUDE_REPOS:
                continue
            repo_count += 1
            private_count += repo["isPrivate"]
            for e in repo["languages"]["edges"]:
                name = e["node"]["name"]
                if name in EXCLUDE_LANGS:
                    continue
                sizes[name] += e["size"]
                colors[name] = e["node"]["color"] or "#8b949e"
        if not d["pageInfo"]["hasNextPage"]:
            break
        after = d["pageInfo"]["endCursor"]
    return sizes, colors, repo_count, private_count


# ---------- SVG ----------
FONT = "-apple-system,'Segoe UI','Hiragino Sans','Noto Sans JP',sans-serif"
STYLE = f"""<style>
  text{{font-family:{FONT};fill:#24292f}}
  .bg{{fill:#ffffff;stroke:#d0d7de}}
  .muted{{fill:#57606a}}
  .grid{{stroke:#d0d7de}}
  @media (prefers-color-scheme: dark){{
    text{{fill:#e6edf3}} .bg{{fill:#0d1117;stroke:#30363d}} .muted{{fill:#8b949e}} .grid{{stroke:#30363d}}
  }}
</style>"""


def esc(s):
    return html.escape(str(s))


def bar_chart(title, data, color, path, subtitle=""):
    W, H = 600, 280
    L, R, T, B = 48, 20, 64, 40
    pw, ph = W - L - R, H - T - B
    vmax = max([v for _, v in data] + [1])
    step = 10 ** (len(str(vmax)) - 1)
    top = ((vmax + step - 1) // step) * step
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">', STYLE,
           f'<rect class="bg" x="0.5" y="0.5" width="{W-1}" height="{H-1}" rx="8"/>',
           f'<text x="20" y="30" font-size="16" font-weight="600">{esc(title)}</text>',
           f'<text class="muted" x="20" y="48" font-size="11">{esc(subtitle)}</text>']
    for i in range(5):
        y = T + ph - ph * i / 4
        out.append(f'<line class="grid" x1="{L}" x2="{W-R}" y1="{y:.1f}" y2="{y:.1f}"/>')
        out.append(f'<text class="muted" x="{L-6}" y="{y+4:.1f}" font-size="10" text-anchor="end">{int(top*i/4)}</text>')
    n = len(data)
    slot = pw / max(n, 1)
    bw = min(slot * 0.62, 44)
    for i, (label, v) in enumerate(data):
        x = L + slot * i + (slot - bw) / 2
        h = ph * v / top if top else 0
        y = T + ph - h
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3" fill="{color}"/>')
        if v:
            out.append(f'<text x="{x+bw/2:.1f}" y="{y-5:.1f}" font-size="10" text-anchor="middle">{v}</text>')
        out.append(f'<text class="muted" x="{x+bw/2:.1f}" y="{H-B+16}" font-size="11" text-anchor="middle">{esc(label)}</text>')
    out.append("</svg>")
    open(path, "w", encoding="utf-8").write("\n".join(out))


def language_chart(sizes, colors, path, subtitle, top_n=8):
    W = 600
    total = sum(sizes.values()) or 1
    items = sorted(sizes.items(), key=lambda kv: -kv[1])
    head, rest = items[:top_n], items[top_n:]
    if rest:
        head.append(("Other", sum(v for _, v in rest)))
        colors = {**colors, "Other": "#8b949e"}
    rows = (len(head) + 1) // 2
    H = 110 + rows * 24
    bx, bw, by = 20, W - 40, 62
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">', STYLE,
           f'<rect class="bg" x="0.5" y="0.5" width="{W-1}" height="{H-1}" rx="8"/>',
           f'<text x="20" y="30" font-size="16" font-weight="600">使用言語の割合</text>',
           f'<text class="muted" x="20" y="48" font-size="11">{esc(subtitle)}</text>',
           '<clipPath id="c"><rect x="%d" y="%d" width="%d" height="12" rx="6"/></clipPath>' % (bx, by, bw),
           '<g clip-path="url(#c)">']
    x = bx
    for name, size in head:
        w = bw * size / total
        out.append(f'<rect x="{x:.2f}" y="{by}" width="{w:.2f}" height="12" fill="{colors.get(name, "#8b949e")}"/>')
        x += w
    out.append("</g>")
    for i, (name, size) in enumerate(head):
        col, row = i % 2, i // 2
        cx = bx + col * (bw / 2)
        cy = by + 36 + row * 24
        out.append(f'<circle cx="{cx+5}" cy="{cy-4}" r="5" fill="{colors.get(name, "#8b949e")}"/>')
        out.append(f'<text x="{cx+16}" y="{cy}" font-size="12">{esc(name)}</text>')
        out.append(f'<text class="muted" x="{cx+bw/2-24}" y="{cy}" font-size="12" text-anchor="end">{size/total*100:.1f}%</text>')
    out.append("</svg>")
    open(path, "w", encoding="utf-8").write("\n".join(out))


def main():
    os.makedirs(OUT, exist_ok=True)
    now = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M JST")

    yearly = yearly_commits()
    monthly = monthly_commits(12)
    sizes, colors, repos, priv = language_totals()

    total = sum(v for _, v in yearly)
    bar_chart("年別コミット数", yearly, "#2da44e", f"{OUT}/commits-yearly.svg",
              f"プライベート含む / 合計 {total} commits / 更新 {now}")
    bar_chart("月別コミット数 (直近12か月)", monthly, "#0969da", f"{OUT}/commits-monthly.svg",
              f"プライベート含む / 更新 {now}")
    language_chart(sizes, colors, f"{OUT}/languages.svg",
                   f"{repos} リポジトリ (うち private {priv}) / フォーク除く / 更新 {now}")

    json.dump({"updated": now, "total_commits": total, "yearly": yearly, "monthly": monthly,
               "languages": dict(sorted(sizes.items(), key=lambda kv: -kv[1]))},
              open(f"{OUT}/stats.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"done: total={total}, repos={repos}, private={priv}")


if __name__ == "__main__":
    main()
