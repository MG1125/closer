#!/bin/bash
# Double-click once. While this Mac is on, Closer keeps itself up to date:
#   Kalshi and S&P / Nasdaq prices every hour, 9:47 am to 3:47 pm on weekdays
#   the full model with live sportsbook odds at 11:17 am and 5:17 pm every day
# (Updates missed while the Mac sleeps run when it wakes.) Turn Off Auto Updates.command removes it.
# Progress goes to logs/auto.log.
cd "$(dirname "$0")"
ROOT="$(pwd)"
AGENTS="$HOME/Library/LaunchAgents"
mkdir -p "$AGENTS" logs
chmod +x scripts/auto_update.sh scripts/publish.sh
cal() { printf '<dict><key>Weekday</key><integer>%s</integer><key>Hour</key><integer>%s</integer><key>Minute</key><integer>%s</integer></dict>' "$1" "$2" "$3"; }
write_plist() {   # label, mode, calendar entries
  cat > "$AGENTS/$1.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$ROOT/scripts/auto_update.sh</string><string>$2</string></array>
  <key>StartCalendarInterval</key><array>$3</array>
  <key>StandardOutPath</key><string>$ROOT/logs/launchd.txt</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/launchd.txt</string>
</dict></plist>
PLIST
}
MK=""; for d in 1 2 3 4 5; do for h in 9 10 11 12 13 14 15; do MK="$MK$(cal $d $h 47)"; done; done
FULL="<dict><key>Hour</key><integer>11</integer><key>Minute</key><integer>17</integer></dict><dict><key>Hour</key><integer>17</integer><key>Minute</key><integer>17</integer></dict>"
write_plist com.closer.markets markets "$MK"
write_plist com.closer.full full "$FULL"
for L in com.closer.markets com.closer.full; do
  launchctl bootout "gui/$(id -u)/$L" 2>/dev/null
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$L.plist" && echo "on: $L"
done
echo
echo "Auto updates are on. Starting the first full update now (a few minutes, in the background)."
launchctl kickstart "gui/$(id -u)/com.closer.full"
echo "You can close this window. Progress is in logs/auto.log."
