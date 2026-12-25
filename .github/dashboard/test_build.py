"""Offline checks for the AUR dashboard generator."""
import json
from pathlib import Path
import re
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import build


class Dashboard(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repository = Path(temp.name) / "PKGBUILDs"
        self.repository.mkdir()
        self.output = Path(temp.name) / "site"

    def use_upstreams(self, content=""):
        path = self.repository / "upstreams.toml"
        path.write_text(content)
        self.enterContext(patch.object(build, "UPSTREAMS", path))

    def package(self, name, urls="", version="1.0"):
        directory = self.repository / name
        directory.mkdir()
        (directory / "PKGBUILD").write_text("exit 1 # Do not execute PKGBUILDs\n")
        (directory / ".SRCINFO").write_text(f"pkgbase = {name}\n\tpkgver = {version}\n{urls}\npkgname = {name}\n")
        return directory

    def test_discovers_packages_without_readme(self):
        self.use_upstreams()
        self.package("python-cgen")
        (self.repository / "unrelated").mkdir()
        self.assertEqual([r["name"] for r in build.packages(self.repository)], ["python-cgen"])
        self.package("python-yte")
        self.assertEqual([r["name"] for r in build.packages(self.repository)], ["python-cgen", "python-yte"])

    def test_discovers_package_names_and_development_variants(self):
        self.use_upstreams()
        names = ["blast+-bin", "muscle", "python-argparse_dataclass", "latex-enumitem",
                 "gnome-shell-extension-impatience", "gnome-shell-extension-impatience-git"]
        for name in names:
            self.package(name)
        split = self.package("split", "url = https://github.com/owner/split")
        with (split / ".SRCINFO").open("a") as info:
            info.write("pkgname = split-docs\n")
        missing = self.repository / "missing"
        missing.mkdir()
        (missing / "PKGBUILD").touch()
        rows = list(build.packages(self.repository))
        self.assertEqual([r["name"] for r in rows], sorted(names + ["split", "split-docs", "missing"]))
        self.assertTrue(next(r for r in rows if r["name"].endswith("-git"))["development"])
        self.assertIsNone(next(r for r in rows if r["name"] == "missing")["config"])
        self.assertEqual(rows[-2]["config"], rows[-1]["config"])

    def test_ids_come_from_srcinfo_and_pypi_takes_precedence(self):
        self.package("example", "source_x86_64 = archive.tar.gz::https://github.com/owner/project/archive/v1.0.tar.gz")
        self.package("python-cgen", "url = https://github.com/owner/other\nsource = https://files.pythonhosted.org/packages/source/c/cgen/cgen-1.0.tar.gz")
        rows = list(build.packages(self.repository))
        self.assertEqual(rows[0]["config"], dict(source="github", github="owner/project", use_max_tag=True, exclude_regex=build.PRERELEASE_TAGS, prefix="v", include_regex=r"v\d.*"))
        self.assertEqual(rows[1]["config"], dict(source="pypi", pypi="cgen"))

    def test_manual_checks_override_only_the_named_package(self):
        split = self.package("imagej", "url = https://github.com/owner/example")
        with (split / ".SRCINFO").open("a") as info:
            info.write("pkgname = imagej-docs\n")
        self.package("blast+-bin")
        self.package("hmmer")
        configs = {row["name"]: row["config"] for row in build.packages(self.repository)}
        self.assertEqual(configs["imagej-docs"]["github"], "owner/example")
        self.assertEqual(configs["imagej"]["source"], "regex")
        headings = "<h3>Version 1.54u 22 December\n<h3>Version 1.51 1 January"
        self.assertEqual(re.findall(configs["imagej"]["regex"], headings), ["1.54u"])
        self.assertEqual(configs["blast+-bin"]["source"], "regex")
        self.assertEqual(configs["hmmer"]["github"], "EddyRivasLab/hmmer")

    def test_hmmer_release_lines_are_checked_separately(self):
        from nvchecker.core import apply_list_options, substitute_version
        tags = ["2.3.2", "2.4dev1", "2.4i", "hmmer-3.4", "infernal-1.1.5"]
        self.package("hmmer")
        self.package("hmmer2")
        expected = {"hmmer": "3.4", "hmmer2": "2.4i"}
        configs = {row["name"]: row["config"] for row in build.packages(self.repository)}
        for name, version in expected.items():
            selected = apply_list_options(tags.copy(), configs[name], name)
            self.assertEqual(substitute_version(selected, configs[name]), version)

    def test_tag_prefixes_and_version_separators(self):
        for url, prefix, separator in [
            ("https://github.com/owner/repo/archive/version-1.0.tar.gz", "version-", None),
            ("https://github.com/owner/repo/archive/refs/tags/release/1.0.zip", "release/", None),
            ("https://github.com/owner/repo/releases/download/io_lib-1-0/io_lib-1.0.tar.gz", "io_lib-", r"\-"),
        ]:
            with self.subTest(url=url):
                config = build.upstream(dict(source=[url], pkgver=["1.0"]))
                self.assertEqual(config["prefix"], prefix)
                self.assertEqual(config.get("from_pattern"), separator)

    def test_ctan_metadata_and_unsupported_sources(self):
        config = build.upstream(dict(source=["https://mirrors.ctan.org/macros/latex/contrib/enumitem.zip"]))
        self.assertEqual(config, dict(source="jq", url="https://www.ctan.org/json/3.0/pkg/enumitem", filter=".version.number"))
        self.assertIsNone(build.upstream(dict(url=["https://example.org/project"])))

    def test_native_nvchecker_filters_and_normalizes_recipe_tags(self):
        from nvchecker.core import apply_list_options, substitute_version
        for tag, packaged, versions, expected in [
            ("version-1.0", "1.0", ["version-1.0", "version-1.1", "version-2.0rc1", "unrelated-9.0"], "1.1"),
            ("v36.3.8i_14-Nov-2020", "36.3.8i", ["v36.3.8h", "v36.3.8i_14-Nov-2020"], "36.3.8i"),
            ("release/30.7.0", "30.7.0", ["release/30.7.0", "release/30.8.0", "release/31.0b1"], "30.8.0"),
        ]:
            with self.subTest(tag=tag):
                config = build.upstream(dict(source=[f"https://github.com/owner/repo/archive/refs/tags/{tag}.tar.gz"], pkgver=[packaged]))
                selected = apply_list_options(versions, config, "example")
                self.assertEqual(substitute_version(selected, config), expected)

    def test_aur_uses_nvchecker_batching_and_github_tag_fallback(self):
        rows = [dict(name="example", development=False,
                     config=dict(source="github", github="owner/repo", use_latest_release=True)),
                dict(name="example-git", development=True, config=None)]
        aur = {"aur:example": {"version": "1.0-1"}, "aur:example-git": {"version": "r100-1"}}
        with patch.object(build, "nvcheck", side_effect=[aur.copy(), {"upstream:example": {"version": "2.0"}}]) as check:
            results = build.releases(rows)
        first = check.call_args_list[0].args[0]
        self.assertEqual(first["aur:example"], dict(source="aur", aur="example"))
        self.assertIn("aur:example-git", first)
        self.assertNotIn("upstream:example-git", first)
        fallback = check.call_args_list[1].args[0]["upstream:example"]
        self.assertTrue(fallback["use_max_tag"])
        self.assertNotIn("use_latest_release", fallback)
        self.assertEqual(results["upstream:example"]["version"], "2.0")
        with patch.object(build, "nvcheck", return_value={"upstream:example": {"version": "2.0"}}) as check:
            build.releases(rows)
        self.assertEqual(check.call_count, 1)

    def test_nvchecker_configuration_and_token(self):
        def run(command, check):
            path = Path(command[command.index("-c") + 1])
            config = tomllib.loads(path.read_text())
            self.assertEqual(config["aur:example"]["source"], "aur")
            self.assertEqual(tomllib.loads((path.parent / "keys.toml").read_text())["keys"]["github"], "test-token")
            self.assertEqual(command[-2:], ["--tries", "3"])
            self.assertTrue(check)
            (path.parent / config["__config__"]["newver"]).write_text(json.dumps({"data": {"aur:example": {"version": "1.0-1"}}}))
        with patch.dict(build.os.environ, GITHUB_TOKEN="test-token"), patch.object(build.subprocess, "run", side_effect=run):
            result = build.nvcheck({"aur:example": dict(source="aur", aur="example")}, self.repository)
        self.assertEqual(result["aur:example"]["version"], "1.0-1")

    def test_classifies_using_arch_versions(self):
        for local, remote, development, status in [
            ("2:1.54t-1", "1.54t", False, "Current"),
            ("0.6g-2", "0.6h", False, "Outdated"),
            ("1.10-3", "v1.9", False, "Review"),
            (None, "1.0", False, "Missing"),
            (None, None, True, "Missing"),
            ("1.0-1", None, False, "Review"),
            ("r100-1", "2.0", True, "Current"),
            ("1.0-1", "<bad>", False, "Review"),
        ]:
            with self.subTest(local=local, remote=remote):
                self.assertEqual(build.classify(local, remote, development)[0], status)

    def test_renders_alphabetically_with_branding_and_no_qa_column(self):
        self.use_upstreams()
        for name in ("zeta", "alpha"):
            self.package(name, f"url = https://github.com/owner/{name}")
        self.package("missing")
        self.package("missing-git")
        self.package("unsupported")
        self.package("example-git")
        results = {"aur:alpha": {"version": "1.0-1"}, "upstream:alpha": {"version": "1.0"},
                   "aur:example-git": {"version": "r100-1"}, "aur:unsupported": {"version": "1.0-1"},
                   "aur:zeta": {"version": "1.0-1"}, "upstream:zeta": {"version": "<unsafe>", "url": "javascript:alert(1)"}}
        with patch.object(build, "releases", return_value=results):
            build.build(self.repository, self.output)
        html = (self.output / "index.html").read_text()
        self.assertLess(html.index(">alpha</a>"), html.index(">missing</a>"))
        self.assertLess(html.index(">missing</a>"), html.index(">zeta</a>"))
        self.assertIn("&lt;unsafe&gt;", html)
        self.assertNotIn("<unsafe>", html)
        self.assertNotIn("javascript:", html)
        self.assertIn('data-sort="package" aria-sort="ascending"', html)
        self.assertIn('data-sort="status"', html)
        self.assertIn("ArchLinux AUR", html)
        self.assertIn('viewBox="0 0 24 24"', html)
        self.assertIn("https://aur.archlinux.org/packages/?SeB=m&amp;K=mschu", html)
        self.assertIn(f'href="{build.REPOSITORY}"', html)
        self.assertNotIn("pkgcheck", html)
        self.assertNotIn("Gentoo", html)
        self.assertNotIn("repology.org", html)
        self.assertIn('class="dot label review" title="No supported upstream ID">Review</span>', html)
        self.assertEqual(html.count('class="dot label missing" title="Package not found in the AUR">Missing</span>'), 2)
        self.assertEqual(html.count('data-status="Missing"'), 2)
        self.assertIn('data-filter="Missing">Missing <b>2</b>', html)
        self.assertIn('<span class="missing" style="flex: 2"></span>', html)
        self.assertIn('class="dot label current">Live</span>', html)
        self.assertIn('data-filter="Current">Current <b>2</b>', html)
        self.assertIn('<span class="current" style="flex: 2"></span>', html)
        self.assertNotIn('data-filter="Live"', html)
        self.assertNotIn("<small>", html)

    def test_manual_check_reaches_nvchecker_and_links_to_release_page(self):
        self.package("imagej")
        results = {"aur:imagej": {"version": "2:1.54t-1"}, "upstream:imagej": {"version": "1.54u"}}
        with patch.object(build, "nvcheck", return_value=results) as check:
            build.build(self.repository, self.output)
        config = check.call_args.args[0]["upstream:imagej"]
        self.assertEqual(config["source"], "regex")
        html = (self.output / "index.html").read_text()
        self.assertIn('href="https://imagej.net/ij/notes.html">1.54u</a>', html)
        self.assertIn('data-status="Outdated"', html)

    def test_removed_packages_keep_remote_versions_and_count_as_missing(self):
        self.use_upstreams("""
            [removed]
            source = "pypi"
            pypi = "example"
            [removed-git]
            source = "github"
            github = "owner/project"
            [gone]
            source = "pypi"
            pypi = "gone"
            [split-docs]
            source = "pypi"
            pypi = "docs"
        """)
        split = self.package("split")
        with (split / ".SRCINFO").open("a") as info:
            info.write("pkgname = split-docs\n")
        results = {
            "aur:removed": {"version": "1.2-1"}, "upstream:removed": {"version": "1.3"},
            "aur:removed-git": {"version": "r100-1"},
            "aur:split": {"version": "1.0-1"}, "aur:split-docs": {"version": "1.0-1"},
            "upstream:split-docs": {"version": "1.0"},
        }
        with patch.object(build, "nvcheck", return_value=results) as check:
            build.build(self.repository, self.output)
        entries = check.call_args.args[0]
        self.assertIn("aur:removed", entries)
        self.assertEqual(entries["upstream:removed"]["pypi"], "example")
        html = (self.output / "index.html").read_text()
        self.assertIn('data-filter="Missing">Missing <b>3</b>', html)
        self.assertEqual(html.count('title="Package missing from the repository">Missing</span>'), 2)
        self.assertIn('title="Package missing from both the repository and the AUR">Missing</span>', html)
        self.assertNotIn(">Live</span>", html)
        self.assertIn(">1.2-1</td>", html)
        self.assertRegex(html, r'data-title="Upstream">\s*1\.3\s*</td>')
        self.assertEqual(html.count(">split-docs</a>"), 1)
        self.assertIn('data-filter="Current">Current <b>1</b>', html)

    def test_empty_or_failed_checks_keep_existing_report(self):
        self.use_upstreams()
        self.output.mkdir()
        (self.output / "index.html").write_text("last good report")
        with self.assertRaisesRegex(SystemExit, "No PKGBUILDs found"):
            build.build(self.repository, self.output)
        self.package("example")
        for data in ({}, {"aur:example": {"version": "1.0-1"}}):
            with patch.object(build, "releases", return_value=data):
                with self.assertRaisesRegex(SystemExit, "No upstream results"):
                    build.build(self.repository, self.output)
        self.assertEqual((self.output / "index.html").read_text(), "last good report")


if __name__ == "__main__":
    unittest.main()
