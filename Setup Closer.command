#!/bin/bash
# Double-click in Finder to set up Closer. Output is also saved to setup.log.
cd "$(dirname "$0")"
bash setup_mac.sh 2>&1 | tee setup.log
echo
echo "Finished. Results are in setup.log. You can close this window."
