#!/bin/bash
# ---------------------------------------------------------------
# One-click launcher for the Emergency City Simulation website.
# Double-click this file to start the site and open it in your browser.
# To stop the site later: close this Terminal window (or press Control+C).
# ---------------------------------------------------------------

# Go to the app folder (the folder this file lives in)
cd "$(dirname "$0")" || exit 1

# A double-clicked .command file does NOT load your normal Terminal setup,
# so Node.js can be "invisible" even when it is installed. The lines below
# add the common places Node.js gets installed so we can find it.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

# Load nvm, if you installed Node with it
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null 2>&1

# Load fnm, if present
if command -v fnm >/dev/null 2>&1; then eval "$(fnm env)" >/dev/null 2>&1; fi

# Load Volta, if present
[ -d "$HOME/.volta/bin" ] && export PATH="$HOME/.volta/bin:$PATH"

echo "==============================================="
echo "  Emergency City Simulation - starting up..."
echo "==============================================="
echo ""

# Check that Node.js / npm can now be found
if ! command -v npm >/dev/null 2>&1; then
  echo "❌ Could not find Node.js on this Mac."
  echo ""
  echo "   If Node is installed in a custom location (nvm? Homebrew?),"
  echo "   add its path to the PATH line near the top of this file."
  echo ""
  echo "   Otherwise install it (2 minutes): https://nodejs.org  (click the LTS button),"
  echo "   then double-click this file again."
  echo ""
  echo "Press any key to close..."
  read -n 1
  exit 1
fi

echo "→ Using Node $(node -v) / npm $(npm -v)"
echo ""

# Install any missing packages (adds socket.io-client the first time)
echo "→ Checking/installing packages (can take a minute the first time)..."
npm install
echo ""

# Open the browser automatically once the server has had a moment to start
( sleep 5; open "http://localhost:5173" ) &

# Start the website (keeps running; prints the local address)
echo "→ Starting the website. Your browser will open at http://localhost:5173"
echo "  (Keep this window open while you use the site.)"
echo ""
npm run dev
