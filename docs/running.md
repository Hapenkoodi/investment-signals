# Keep the dashboard running

For a machine that is on all the time. The examples are for Linux with systemd.

## Start it as a service

Save this as `~/.config/systemd/user/investment-signals.service`, with your own path:

```ini
[Unit]
Description=investment-signals dashboard
StartLimitIntervalSec=0

[Service]
WorkingDirectory=/path/to/investment-signals
ExecStart=%h/.local/bin/uv run --frozen investment-signals web --no-browser
Restart=always
RestartSec=30
SuccessExitStatus=143
NoNewPrivileges=yes

# Restart it also when it runs but does not answer.
WatchdogSec=180
NotifyAccess=all
WatchdogSignal=SIGTERM
TimeoutStopSec=30

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now investment-signals.service
loginctl enable-linger
```

`enable-linger` starts it with the machine, before you log in. Add `--host` to use it [from another device](../README.md#use-it-from-another-device).

How the watchdog works:

- Every minute the dashboard makes a request to itself. When it gets an answer, it tells systemd.
- When systemd has heard nothing for three minutes, it ends the dashboard and starts it again.
- `NotifyAccess=all` is needed, because `uv` starts the dashboard as its child.
- `WatchdogSignal=SIGTERM` ends it without a memory dump, which could have your holdings in it.
- The watchdog needs version 1.10.0 or newer. An older version never tells systemd anything, so it would be restarted every three minutes.

## A message when something is wrong

`investment-signals health` checks the dashboard and the systemd units you name. It prints a message only when something is new, and sends nothing itself.

```text
Investment Signals 2026-01-02 03:04

- The dashboard does not answer.
- The last run of my-backup failed. The reason is in: journalctl --user -u my-backup
```

- Each trouble is told once, and once more when it is over. A backup that keeps failing is not told again every day.
- A break of less than about 40 seconds, such as an update, is not told.
- It also tells when systemd had to start one of the units again.
- The exit code is 1 while there is a trouble.

See the state now, without remembering it:

```bash
uv run investment-signals health --all --unit my-backup.service
```

With [OpenClaw](https://docs.openclaw.ai/) and Telegram, make a job that runs every ten minutes. Replace the path, the units, and the chat id, as in [the weekly message](weekly.md#telegram-through-openclaw):

```bash
openclaw automations create "*/10 * * * *" \
  --tz Europe/Helsinki \
  --name "Dashboard health" \
  --command 'uv run --quiet investment-signals health --unit investment-signals.service --unit my-backup.service 2>data/private/health.log || true' \
  --command-cwd /path/to/investment-signals \
  --timeout-seconds 180 \
  --announce --channel telegram --to "123456789"
```

The message leaves from the same machine. When the machine is off, the network is down, or the scheduler itself has stopped, no message comes.
