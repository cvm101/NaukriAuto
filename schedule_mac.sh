#!/usr/bin/env bash
# Registers (or removes) the twice-daily launchd job on macOS.
#
#   bash schedule_mac.sh                   install: 09:00 and 15:00
#   bash schedule_mac.sh --remove          uninstall
#   bash schedule_mac.sh --times 08:30,17:00
#
# The job runs run_daily.py (profile refresh + applying). A LaunchAgent runs
# under your account, so the Mac must be on — it will not wake from sleep the
# way Windows Task Scheduler does. Enable "Power Nap" in System Settings ->
# Battery if you want background activity while sleeping.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv/bin/python"
LABEL="com.profilerefresher.daily"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
TIMES="09:00,15:00"
REMOVE=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --remove) REMOVE=true; shift ;;
        --times)  TIMES="$2"; shift 2 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

if $REMOVE; then
    launchctl unload "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed launchd job $LABEL."
    exit 0
fi

if [ ! -f "$PYTHON" ]; then
    echo "Virtual environment not found. Run: bash install.sh"
    exit 1
fi

# Build StartCalendarInterval entries for each time.
INTERVALS=""
IFS=',' read -ra TIME_LIST <<< "$TIMES"
for t in "${TIME_LIST[@]}"; do
    t="${t// /}"
    HOUR="${t%%:*}"
    MINUTE="${t##*:}"
    INTERVALS="${INTERVALS}
        <dict>
            <key>Hour</key>   <integer>${HOUR#0}</integer>
            <key>Minute</key> <integer>${MINUTE#0}</integer>
        </dict>"
done

LOG_OUT="$ROOT/logs/launchd-stdout.log"
LOG_ERR="$ROOT/logs/launchd-stderr.log"
mkdir -p "$ROOT/logs"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
    "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>

    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON</string>
        <string>$ROOT/run_daily.py</string>
        <string>--scheduled</string>
    </array>

    <key>WorkingDirectory</key>
    <string>$ROOT</string>

    <key>EnvironmentVariables</key>
    <dict>
        <key>PLAYWRIGHT_BROWSERS_PATH</key>
        <string>$ROOT/browsers</string>
    </dict>

    <key>StartCalendarInterval</key>
    <array>$INTERVALS
    </array>

    <key>StandardOutPath</key>
    <string>$LOG_OUT</string>
    <key>StandardErrorPath</key>
    <string>$LOG_ERR</string>

    <key>RunAtLoad</key>
    <false/>
</dict>
</plist>
PLIST

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"

echo "Scheduled '$LABEL' at $TIMES daily."
echo "A browser window will appear during each run — Naukri requires a visible browser."
echo ""
echo "Read the result:  cat logs/last-run.txt"
echo "Remove:           bash schedule_mac.sh --remove"
echo "Run now:          launchctl start $LABEL"
