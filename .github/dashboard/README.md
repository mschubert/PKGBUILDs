# ArchLinux AUR dashboard

The [package dashboard](https://mschubert.github.io/PKGBUILDs/) is built by
[`aur.yml`](../workflows/aur.yml). Select GitHub Actions as the repository's
Pages source to enable publishing. The workflow builds daily, on package or
dashboard changes to master, and on manual runs.

To generate a local report from a PKGBUILDs checkout, install
`.github/dashboard/requirements.txt` in a virtual environment, install Arch's `vercmp`
(`makepkg` on Ubuntu), and run
`python .github/dashboard/build.py . _site` from the repository root.

The generator discovers top-level PKGBUILD directories and reads package names,
upstream project IDs and tag conventions from `.SRCINFO`. It includes split
packages and development variants. Packages added to the checkout appear
automatically. No PKGBUILD is executed.

nvchecker batches AUR version requests and checks PyPI, GitHub and CTAN
directly. GitHub archive URLs track tags using the recipe's tag convention,
excluding common prerelease names. Release assets use stable GitHub releases
with a tag fallback. Arch's native `vercmp` compares versions,
ignoring AUR epochs and package releases. Development packages have a green
Live badge and count as Current in the summary and filter.
Unsupported or missing upstream metadata stays visible as
Review, with the reason shown on hover. A completely failed
upstream lookup prevents publication. GitHub Actions supplies its read-only
token for GitHub API requests. Locally, `GITHUB_TOKEN` is optional.

The Arch Linux SVG is from [Simple Icons](https://simpleicons.org/), using the
[Arch Linux logo](https://archlinux.org/art/). The Arch Linux name and logo
remain subject to its [trademark policy](https://terms.archlinux.org/docs/trademark-policy/).
