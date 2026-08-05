# blivedm upstream provenance

This directory contains the unchanged Python package sources from:

- Repository: `https://github.com/xfgryujk/blivedm`
- Commit: `5e01cdfa759a2fb5fdbe6db671cd8acd4e796d73`
- Package version: `1.1.5`
- Upstream `blivedm/` tree: `5a57503dafc8fd0ae99e38a6e36600f222239aab`
- License: MIT; the upstream license is preserved as `LICENSE` in this directory.

The upstream package metadata constrained `aiohttp` to `~=3.9.0` and
`Brotli` to `~=1.1.0`. Those ranges contain currently known security issues.
This project therefore vendors the unchanged package source instead of
installing the upstream distribution metadata, and supplies audited runtime
dependencies from the project's top-level `requirements.txt`.
