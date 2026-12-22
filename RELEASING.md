# Releasing

1. Set the version in `clidesk/__init__.py`, `packaging/aur/PKGBUILD`,
   `packaging/rpm/clidesk.spec`, the README and the metainfo file (with the date).
2. Commit, then `git tag v1.0.0 && git push origin main v1.0.0`.
3. The release workflow tests, builds the packages and makes a **draft** release.
   Try the packages, then publish it.
4. AUR: in `packaging/aur`, run `updpkgsums && makepkg --printsrcinfo > .SRCINFO`
   and push both files to `ssh://aur@aur.archlinux.org/clidesk.git`.

Never change the application id: it is part of every application users created.
