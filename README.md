PKGBUILDs
=========

This is a collection of PKGBUILDs I maintain for the [Archlinux User
Repository](https://aur.archlinux.org/packages/?SeB=m&K=mschu)

Rationale
---------

AUR is git-based, but I wanted to have a collection of my build scripts on
Github without duplicating them.

Here, I use `git subtree` to maintain each package in this repository and at
the same time be able to push to the AUR.

Adding a package from AUR
-------------------------

Add a package that already exists in the AUR to the local tree. Always try this
first when submitting a new package, the repository may exist but not be listed
on the web page.

```
./init_or_update.sh <package>
```

Committing
----------

Just use a normal git commit, but ideally commit changes to each PKGBUILD
directory separately.

Uploading to AUR
----------------

This pushes packages to both AUR (subtree) and Github (full repository). If the
package does not exist in AUR it will be created:

```
./aur_upload.sh <pkgname(s)>
```

Removing a package
------------------

This will remove the local directory and the package remote. To fully delete
the package, [file a deletion
request](https://wiki.archlinux.org/index.php/Arch_User_Repository#Other_requests).

```
./remove_package <pkgname(s)>
```

Package versions
----------------

[Package status dashboard](https://mschubert.github.io/PKGBUILDs/) compares
AUR versions with upstream releases and is updated daily.

Packages moved to official repositories include `git-lfs`, `gperftools`,
`python-datrie`, `python-llvmlite`, `python-numba`, and `symengine`.
