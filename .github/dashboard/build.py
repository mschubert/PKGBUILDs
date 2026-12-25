"""Build an AUR package dashboard using direct upstream checks."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import quote, unquote

from jinja2 import Environment, FileSystemLoader

REPOSITORY = "https://github.com/mschubert/PKGBUILDs"
UPSTREAMS = Path(__file__).with_name("upstreams.toml")
STATUSES = ("Missing", "Outdated", "Review", "Current")
VCS_SUFFIX = re.compile(r"-(git|hg|svn|bzr)$")
PRERELEASE_TAGS = r"(?i).*(?:alpha|beta|rc|pre|dev)[._-]?\d*|.*\d[ab]\d+"


def srcinfo(directory):
    data = defaultdict(list)
    path = directory / ".SRCINFO"
    if path.exists():
        for line in path.read_text().splitlines():
            key, separator, value = line.strip().partition(" = ")
            if separator:
                data[key].append(value)
    return data


def upstream(data):
    """Recognize project IDs from package download URLs and homepages."""
    sources = [value.split("::", 1)[-1] for key, values in data.items()
               if key == "source" or key.startswith("source_") for value in values]
    urls = sources + data.get("url", [])
    for url in urls:
        match = re.search(r"https?://(?:files\.pythonhosted\.org/packages/source/[^/]+/|pypi\.org/project/)([\w.-]+)", url)
        if match:
            return dict(source="pypi", pypi=match[1])
    for url in urls:
        match = re.search(r"https?://(?:www\.)?github\.com/([\w.-]+/[\w.-]+)", url)
        if not match:
            continue
        project = match[1].removesuffix(".git")
        # A recipe downloading an archive tracks tags, which may be newer than
        # the GitHub Releases page. Release assets use the stable release API.
        config = dict(source="github", github=project)
        if "/archive/" in url:
            config.update(use_max_tag=True, exclude_regex=PRERELEASE_TAGS)
        else:
            config["use_latest_release"] = True
        # Preserve the package's tag convention, such as version-, release/ or v.
        tag = re.search(r"/(?:archive/(?:refs/tags/)?|releases/download/)(.+)", url)
        version = next(iter(data.get("pkgver", [])), "")
        if tag and version:
            tag = unquote(tag[1])
            if "/releases/download/" in url:
                tag = tag.rsplit("/", 1)[0]
            else:
                tag = re.sub(r"\.(?:tar\.(?:gz|bz2|xz)|zip)$", "", tag)
            for separator in (".", "-", "_"):
                encoded = version.replace(".", separator)
                prefix, found, suffix = tag.partition(encoded)
                if found and (not suffix or (separator == "." and suffix.startswith("_"))):
                    if prefix:
                        config["prefix"] = prefix
                        if config.get("use_max_tag"):
                            config["include_regex"] = re.escape(prefix) + r"\d.*"
                    if separator != ".":
                        config.update(from_pattern=re.escape(separator), to_pattern=".")
                    elif suffix:
                        # Some recipes omit a tag's trailing build date.
                        config.update(from_pattern=r"_.*$", to_pattern="")
                    break
        return config
    for url in urls:
        match = re.search(r"https?://(?:[^/]+\.)?ctan\.org/(?:pkg/([\w.-]+)|.*?/([\w.-]+)\.zip)", url)
        if match:
            project = match[1] or match[2]
            return dict(source="jq", url=f"https://www.ctan.org/json/3.0/pkg/{project}", filter=".version.number")
    return None


def packages(repository):
    """Include every package in the checkout or the manual upstream checks."""
    local = {}
    for path in sorted(repository.glob("*/PKGBUILD")):
        directory = path.parent
        data = srcinfo(directory)
        config = upstream(data)
        # Split packages inherit upstream metadata from their package base.
        for package in data.get("pkgname", [directory.name]):
            local[package] = config
    with UPSTREAMS.open("rb") as source:
        overrides = tomllib.load(source)
    for package, config in (local | overrides).items():
        yield dict(name=package, development=bool(VCS_SUFFIX.search(package)),
                   in_repository=package in local, config=config)


def nvcheck(entries, directory, tag="releases"):
    config = ['[__config__]', 'oldver = "old.json"', f'newver = "{tag}.json"']
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        (directory / "keys.toml").write_text(f"[keys]\ngithub = {json.dumps(token)}\n")
        config.append('keyfile = "keys.toml"')
    for name, options in entries.items():
        config.append(f"[{json.dumps(name)}]")
        for key, value in options.items():
            config.append(f"{key} = {json.dumps(value)}")
    path = directory / f"{tag}.toml"
    path.write_text("\n".join(config) + "\n")
    subprocess.run([sys.executable, "-m", "nvchecker", "-c", str(path), "--tries", "3"], check=True)
    return json.loads((directory / f"{tag}.json").read_text())["data"]


def releases(rows):
    entries = {}
    for row in rows:
        entries[f'aur:{row["name"]}'] = dict(source="aur", aur=row["name"])
        if row["config"] and not row["development"]:
            entries[f'upstream:{row["name"]}'] = row["config"]
    if not entries:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        results = nvcheck(entries, directory)
        fallback = {}
        for name, config in entries.items():
            if config.get("use_latest_release") and name not in results:
                options = {k: v for k, v in config.items() if k != "use_latest_release"}
                options.update(use_max_tag=True, exclude_regex=PRERELEASE_TAGS)
                fallback[name] = options
        if fallback:
            results.update(nvcheck(fallback, directory, "tags"))
        return results


def classify(packaged, upstream, development=False, in_repository=True):
    if not in_repository:
        if not packaged:
            return "Missing", "Package missing from both the repository and the AUR"
        return "Missing", "Package missing from the repository"
    if not packaged:
        return "Missing", "Package not found in the AUR"
    if development:
        return "Current", ""
    if not upstream:
        return "Review", "No upstream result"
    # Epoch and pkgrel are packaging details, unrelated to upstream releases.
    local = packaged.split(":", 1)[-1].rsplit("-", 1)[0]
    remote = upstream.removeprefix("v")
    if not re.fullmatch(r"\d[\w.+~-]*", remote):
        return "Review", "Unrecognized upstream version"
    difference = int(subprocess.check_output(["vercmp", local, remote], text=True).strip())
    if difference > 0:
        return "Review", "AUR ahead of upstream"
    return ("Outdated" if difference < 0 else "Current"), ""


def build(repository, output):
    rows = list(packages(repository))
    if not rows:
        raise SystemExit("No PKGBUILDs found. Keeping the last published report.")
    results = releases(rows)
    if not any(key.startswith("upstream:") for key in results):
        raise SystemExit("No upstream results. Keeping the last published report.")
    for row in rows:
        row["packaged"] = results.get(f'aur:{row["name"]}', {}).get("version")
        result = results.get(f'upstream:{row["name"]}', {})
        row["upstream"] = result.get("version")
        url = result.get("url") or ""
        if not url.startswith(("https://github.com/", "https://pypi.org/", "https://www.ctan.org/")):
            url = (row["config"] or {}).get("url", "")
        row["url"] = url if url.startswith("https://") else None
        row["package_url"] = f'https://aur.archlinux.org/packages/{quote(row["name"], safe="")}'
        row["status"], row["reason"] = classify(
            row["packaged"], row["upstream"], row["development"], row["in_repository"]
        )
        if row["status"] == "Review" and not row["config"]:
            row["reason"] = "No supported upstream ID"
    rows.sort(key=lambda row: row["name"].casefold())
    counts = Counter(row["status"] for row in rows)
    print(f"{len(rows)} packages: {dict(counts)}")
    env = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=True)
    html = env.get_template("index.html").render(
        rows=rows, counts=counts, statuses=STATUSES, repository_url=REPOSITORY,
        checked=datetime.now(timezone.utc).strftime("%d %b %Y · %H:%M UTC"),
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path, help="PKGBUILDs checkout")
    parser.add_argument("output", type=Path, help="Directory for the generated site")
    args = parser.parse_args()
    build(args.repository, args.output)
