#!/bin/bash
# Double-click to stop Closer's scheduled updates. Turn On Auto Updates.command starts them again.
for L in com.closer.markets com.closer.full; do
  launchctl bootout "gui/$(id -u)/$L" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/$L.plist"
done
echo "Auto updates are off."
