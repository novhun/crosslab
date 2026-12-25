# Changelog

All notable changes to CrossLab are documented in this file.
Versions follow [Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`).

## [Unreleased]

- _Add upcoming features or fixes here before running `./version.sh`._

## [1.13.0] - 2026-12-25

- Group devices without an agent by type or by OS in the 3D lab, each with its own model; show the guessed OS in the network list.
- Settings: redesigned page with a professional multi-column layout, icons and per-tab intros, plus a Transparency & oversight section — choose how staff are told about detailed monitoring and remote access (written notice, must-accept, or silent), and alert admins when a non-admin opens a remote terminal, remote screen or live view.
- Redesigned the Settings page with a multi-column layout, icons, and per-tab introductions.
- Added Transparency & oversight controls in Settings to configure how staff are notified about detailed monitoring and remote access (written notice, must-accept, or silent) and to alert admins when a non-admin opens a remote terminal, remote screen, or live view.
- Grouped agentless devices by type or OS in the 3D lab with dedicated models, and displayed the guessed OS in the network list.

## [1.12.1] - 2026-12-25

- Add CrossLab desktop launcher build workflow and enhancements to the desktop application.
- Add interactive menu, agy-powered release note generation, and automatic version bumping to version.sh.
- Update GitHub Actions versions and improve release workflow logic.

## [1.12.0] - 2026-12-25

- Limit a computer user to chosen apps: every other app window is closed (`0011_user_apps`).

## [1.11.0] - 2026-12-25

- Add device seating management (`0008_device_seating`).
- Add rejoin requests for removed devices (`0009_rejoin_requests`).
- Add host details and network vendor/SNMP identification (`0010_host_details`).
- Add agent self-locate, language selection, and neighbour MAC reporting.
- Add desktop app setup packaging and build scripts (`build.py`, `build.sh`, `build.cmd`, `packaging/`).
- Update documentation, checklist, and translations across all 5 languages.

## [1.5.1] - 2026-12-24

- Add remote sessions support (`0005_remote_sessions`).
- Add computer users and login hours management (`0006_computer_users`).
- Add application icons inventory support (`0007_app_icons`).

## [1.2.0] - 2026-12-24

- Add support for additional Linux package managers and mobile web app interface (`0004_phones`).
- Add multi-language support (English, Khmer, Chinese, Vietnamese, Lao) across web, server, and agent.
- Add CrossLab logo assets and integrate branding across client and agent.
- Fix sidebar menu to scroll independently of the sider header.

## [1.1.0] - 2026-12-24

- Initial CrossLab release (server, web dashboard, agent, watchdog, tray, browser extension).
