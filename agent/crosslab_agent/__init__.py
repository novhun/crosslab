"""CrossLab agent. Runs on every managed computer. Three processes:
watchdog (the OS service) -> agent (privileged, talks to the server) <- session (tray, in the user's desktop)."""
VERSION = "1.13.0"
