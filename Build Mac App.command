#!/bin/bash
# Double-click in Finder to build and open the Closer Mac app (no Xcode needed).
cd "$(dirname "$0")"
bash build_mac_app.sh 2>&1 | tee build_mac.log
echo
echo "Finished. Details are in build_mac.log. You can close this window."
