#!/usr/bin/env python3
"""JobHuntKE job updater. Runs on GitHub every 3 hours and writes docs/jobs.json.
Keeps only Kenya/Africa-eligible roles posted (or first listed) in the last 14 days, from employers' own career pages."""
import json, re, os, datetime as dt, urllib.request, urllib.error, xml.etree.ElementTree as ET
from urllib.parse import urljoin
from email.utils import parsedate_to_datetime

MAX_DAYS = 14
# ADD MORE EMPLOYERS HERE: (platform, company id on that platform, display name)
# Platforms: workable, teamtailor, recruitee, lever, greenhouse. The id is the part of the careers link, e.g.
# apply.workable.com/pavago -> "pavago";  remoteworld.teamtailor.com -> "remoteworld"
SOURCES = [
    ("workable", "pavago", "Pavago"),
    ("teamtailor", "remoteworld", "Remote World"),
    ("workable", "cloudfactory", "CloudFactory"),
    ("greenhouse", "samainc", "Sama"),
    ("recruitee", "dvtcareers", "DVT"),
    # Career pages with no public feed: ("html", careers page link, name, pattern for job links). First-listed date is used.
    ("html", "https://influx.com/careers", "Influx", r"/careers/jobs/\d+-[a-z0-9-]+"),
    ("html", "https://careers-page.com/tanacareers", "Tana", r"/tanacareers/job/[A-Za-z0-9]+"),
    ("html", "https://www.careers-page.com/operationsarmy-careers", "Operations Army", r"/operationsarmy-careers/job/[A-Za-z0-9]+"),
    ("teamtailor", "careers.getray.ai", "RAY AI"),  # a full web address also works
    # ("recruitee", "dvtcareers", "DVT"),
    # ("lever", "company-id", "Company Name"),
]
KEYWORDS = ("kenya", "nairobi", "mombasa", "africa", "worldwide", "anywhere in the world")

def eligible(text):
    t = text.lower().replace("south africa", "").replace("south african", "")  # South Africa-only roles are not Kenya-eligible
    return any(k in t for k in KEYWORDS)
DEAD = ("no longer accepting", "no longer available", "position has been filled", "job is closed", "this job has expired", "page not found")
UA = {"User-Agent": "Mozilla/5.0 (JobHuntKE job updater)"}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "jobs.json")

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        return r.read().decode("utf-8", "replace")

def day(value):
    return value.date().isoformat()

def from_workable(slug):
    data = json.loads(get("https://apply.workable.com/api/v1/widget/accounts/%s?details=true" % slug))
    for j in data.get("jobs", []):
        posted = str(j.get("published_on") or j.get("created_at") or "")[:10]
        yield j.get("title", ""), j.get("application_url") or j.get("url") or j.get("shortlink"), posted, json.dumps(j)

def from_teamtailor(slug):
    base = ("https://" + slug) if "." in slug else ("https://%s.teamtailor.com" % slug)
    try:
        root = ET.fromstring(get(base + "/jobs.rss"))
        for it in root.iter("item"):
            when = it.findtext("pubDate")
            posted = day(parsedate_to_datetime(when)) if when else ""
            yield it.findtext("title", ""), it.findtext("link"), posted, ET.tostring(it, encoding="unicode")
        return
    except Exception:
        pass  # no RSS feed: read the careers page instead
    page = get(base + "/jobs")
    paths = sorted(set(re.findall(r'href="(?:%s)?(/jobs/\d+-[a-z0-9-]+)' % re.escape(base), page)))
    for path in paths:
        html = get(base + path)
        m = re.search(r'"datePosted"\s*:\s*"(\d{4}-\d{2}-\d{2})', html)
        title = re.sub(r"^\d+-", "", path.split("/")[-1]).replace("-", " ").title()
        yield title, base + path, m.group(1) if m else "", html

def page_title(html):
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S) or re.search(r"<title>(.*?)</title>", html, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""

def from_html(url, pattern):
    page = get(url)
    links = []
    for href in re.findall(r'href="([^"#?]*)"', page):
        full = urljoin(url, href)
        if re.search(pattern, full) and full not in links:
            links.append(full)
    for link in links[:40]:
        html = get(link)
        m = re.search(r'"datePosted"\s*:\s*"(\d{4}-\d{2}-\d{2})', html)
        yield page_title(html), link, m.group(1) if m else "", html

def from_recruitee(slug):
    for o in json.loads(get("https://%s.recruitee.com/api/offers/" % slug)).get("offers", []):
        yield o.get("title", ""), o.get("careers_url"), str(o.get("published_at") or "")[:10], json.dumps(o)

def from_lever(slug):
    for o in json.loads(get("https://api.lever.co/v0/postings/%s?mode=json" % slug)):
        posted = day(dt.datetime.fromtimestamp(o["createdAt"] / 1000, dt.timezone.utc)) if o.get("createdAt") else ""
        yield o.get("text", ""), o.get("hostedUrl"), posted, json.dumps(o)

def from_greenhouse(slug):
    data = json.loads(get("https://boards-api.greenhouse.io/v1/boards/%s/jobs?content=true" % slug))
    for j in data.get("jobs", []):
        yield j.get("title", ""), j.get("absolute_url"), str(j.get("first_published") or j.get("updated_at") or "")[:10], json.dumps(j)

def remote_ok(text):
    t = text.lower()
    return "remote" in t or '"telecommuting": true' in t or "work from home" in t

READERS = {"greenhouse": from_greenhouse, "workable": from_workable, "teamtailor": from_teamtailor, "recruitee": from_recruitee, "lever": from_lever}

def category(title):
    t = title.lower()
    if any(w in t for w in ("tech", "qa", "tester", "testing", "help desk", "it support", "support engineer")): return "tech"
    if any(w in t for w in ("sales", "sdr", "bdr", "appointment", "lead gen", "business development", "outbound", "closer", "telemarket", "cold call")): return "sales"
    if any(w in t for w in ("virtual", "assistant", "admin", "secretary")): return "va"
    if any(w in t for w in ("customer", "support", "service", "chat", "agent", "call")): return "cs"
    if any(w in t for w in ("data", "entry", "operations", "coordinator", "clerk", "annotat", "transcri")): return "data"
    if any(w in t for w in ("content", "social", "writer", "copy", "marketing", "community")): return "content"
    return None  # not one of our five fields: skipped

def experience(title, text):
    t = title.lower()
    if any(w in t for w in ("senior", "lead", "head of", "manager", "principal")): return "senior"
    if any(w in t for w in ("junior", "entry", "intern", "graduate", "trainee")): return "entry"
    m = re.search(r"(\d+)\s*\+?\s*(?:-\s*\d+\s*)?years", text.lower())
    if m:
        n = int(m.group(1))
        return "entry" if n <= 1 else ("mid" if n <= 3 else "senior")
    return "any"

def hours(text):
    t = text.lower()
    if "part-time" in t or "part time" in t: return "pt"
    if "full-time" in t or "full time" in t: return "ft"
    return "other"

def alive(url):
    try:
        body = get(url)[:300000].lower()
    except urllib.error.HTTPError as e:
        return e.code not in (404, 410)
    except Exception:
        return True
    return not any(p in body for p in DEAD)

def main():
    today, jobs, seen, ok_sources = dt.datetime.now(dt.timezone.utc).date(), [], set(), 0
    try:
        with open(OUT, encoding="utf-8") as fh:
            first_seen = json.load(fh).get("seen", {})  # remembers when we first saw roles that show no posting date
    except Exception:
        first_seen = {}
    seen_now = {}
    for src in SOURCES:
        platform, slug, name = src[0], src[1], src[2]
        try:
            items = list(from_html(slug, src[3]) if platform == "html" else READERS[platform](slug))
            ok_sources += 1
        except Exception as e:
            print("SOURCE FAILED %s/%s: %s" % (platform, slug, e))
            continue
        kept = 0
        for title, url, posted, text in items:
            undated = not posted
            if undated and url:
                posted = first_seen.get(url, today.isoformat())
                seen_now[url] = posted
            try:
                age = (today - dt.date.fromisoformat(posted)).days
            except Exception:
                continue
            cat = category(title)
            if not url or url in seen or cat is None or age < -1 or age > MAX_DAYS: continue
            if not remote_ok(text) or not eligible(text) or any(w in title.lower() for w in ("developer", "programmer", "devops")): continue
            if not alive(url): continue
            seen.add(url); kept += 1
            jobs.append({"t": "%s (%s)" % (title.strip(), name), "cat": cat, "hrs": hours(text), "exp": experience(title, text),
                         "pay": "unknown", "rate": "Pay not listed - confirm when you apply",
                         "note": "%s: listed on the employer's own careers page." % name, "url": url, "posted": posted, **({"seen": True} if undated else {})})
        print("%s: %d fresh roles kept" % (name, kept))
    if ok_sources == 0:
        print("All sources failed: keeping the previous jobs.json")
        return
    jobs.sort(key=lambda j: j["posted"], reverse=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "max_days": MAX_DAYS, "jobs": jobs, "seen": seen_now}, f, indent=1)
    print("Wrote %d jobs" % len(jobs))

if __name__ == "__main__":
    main()

