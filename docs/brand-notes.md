# Assets and licenses

The documentation and original assets under `docs/` use the [MIT license](LICENSE). This license does not apply to the application source. Third-party packages and assets retain their own licenses.

## Fonts and icons

| Asset | Used in | Source and license |
| --- | --- | --- |
| Hanken Grotesk | Console interface | `@fontsource-variable/hanken-grotesk`, SIL Open Font License |
| JetBrains Mono | Console technical text | `@fontsource/jetbrains-mono`, SIL Open Font License |
| Lucide | Console icons | `lucide-react`, ISC license |
| System fonts | Documentation | Fonts already available on the reader's device |

Fonts and icons are installed through npm, with their license files in their packages. The build bundles them, so the console makes no requests to a font service.

## Original artwork

The Reeve mark and the storefront's tote, bottle and notebook illustrations are original SVG assets. The product illustrations live in `docker/wordpress/assets/` and do not depend on an external image service.
