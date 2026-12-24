# Changelog

Notable changes to Reeve. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases will use [semantic versioning](https://semver.org/).

## Unreleased

### Changed

- The project is now called Reeve. It was developed as Harbor. Environment variables, request headers, the session cookie, key prefix, images and Kubernetes resources use the new name, so an existing Harbor installation cannot be upgraded in place.
- The Python package moved from `backend` to `reeve`.
- The console bundles Hanken Grotesk, and its build no longer downloads a font.

### Removed

- `X-Commerce-Target` and `X-Commerce-Read-Only` request headers.
- Sample store upgrades from unreleased versions.
