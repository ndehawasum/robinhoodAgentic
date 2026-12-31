#!/bin/zsh
# Install the quote collector as a launchd agent (macOS): weekdays at 10:15 and 15:45 New York time.
# launchd uses the Mac's local time zone, so the two times are converted from New York to local here;
# rerun this after changing the Mac's time zone. `fr.quotes --scheduled` skips holidays, early closes
# and runs that fire late (e.g. on wake from sleep), so a wrong-time file is never written.
#   ./scheduler/install_collector.sh            install or reinstall
#   ./scheduler/install_collector.sh remove     uninstall
set -e
LABEL=com.robinhoodagentic.quotes
PLIST=~/Library/LaunchAgents/$LABEL.plist
RESEARCH=$(cd "$(dirname "$0")/.." && pwd)
PY=$(command -v python3)
launchctl bootout gui/$(id -u)/$LABEL 2>/dev/null || true
if [[ $1 == remove ]]; then rm -f $PLIST; echo removed; exit 0; fi
mkdir -p $RESEARCH/data/quotes
entries=""
for ny in 10:15 15:45; do
  local_t=$($PY -c "import datetime as d, zoneinfo as z; t=d.datetime.combine(d.date.today(), d.time(*map(int,'$ny'.split(':'))), z.ZoneInfo('America/New_York')).astimezone(); print(t.hour, t.minute)")
  h=${local_t% *}; m=${local_t#* }
  for wd in 1 2 3 4 5; do
    entries+="    <dict><key>Weekday</key><integer>$wd</integer><key>Hour</key><integer>$h</integer><key>Minute</key><integer>$m</integer></dict>
"
  done
done
cat > $PLIST <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$RESEARCH</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-m</string><string>fr.quotes</string><string>--scheduled</string></array>
  <key>StartCalendarInterval</key>
  <array>
$entries  </array>
  <key>StandardOutPath</key><string>$RESEARCH/data/quotes/collector.log</string>
  <key>StandardErrorPath</key><string>$RESEARCH/data/quotes/collector.err</string>
</dict>
</plist>
PL
launchctl bootstrap gui/$(id -u) $PLIST
echo "installed $PLIST"
