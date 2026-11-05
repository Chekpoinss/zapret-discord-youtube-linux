#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ! command -v gh >/dev/null; then
    if command -v dnf >/dev/null; then
        sudo dnf install -y gh
    elif command -v apt-get >/dev/null; then
        sudo apt-get update
        sudo apt-get install -y gh
    elif command -v pacman >/dev/null; then
        sudo pacman -S --needed gh
    else
        echo 'Install GitHub CLI (gh), then run this script again.' >&2
        exit 1
    fi
fi
# Check connectivity before entering the device authorization flow.
if ! curl --silent --show-error --location --head --connect-timeout 8 --max-time 12 https://github.com/login/device >/dev/null; then
    echo 'GitHub is unreachable using the current network/proxy settings.' >&2
    echo 'This does not mean your VPN is off: GitHub may be unreachable even while other sites work.' >&2
    echo 'Check https://github.com/login/device in your browser and the route to github.com in your VPN.' >&2
    echo 'If your proxy is stale, try: env -u HTTPS_PROXY -u HTTP_PROXY -u ALL_PROXY -u https_proxy -u http_proxy -u all_proxy ./publish.sh' >&2
    exit 1
fi
if ! gh auth token --hostname github.com >/dev/null 2>&1; then
    if ! gh auth login --hostname github.com --git-protocol https --web; then
        echo 'GitHub login did not finish. No repository was created by this attempt.' >&2
        echo 'Check access to github.com/login/device (not only api.github.com), then run ./publish.sh again.' >&2
        exit 1
    fi
fi
owner=$(gh api user --jq .login)
repo=${1:-zapret-discord-youtube-linux}
if [[ ! "$repo" =~ ^[A-Za-z0-9_.-]+$ ]]; then echo 'Invalid repository name.' >&2; exit 1; fi
if git remote get-url origin >/dev/null 2>&1; then
    echo 'A remote already exists. Review git remote -v before publishing.' >&2
    exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
    echo 'Uncommitted changes found. Review and commit them before publishing.' >&2
    exit 1
fi
gh repo create "$owner/$repo" --public --source=. --remote=origin --push --description 'Flowseal strategies on Linux: original-style menu, automatic setup, nfqws + nftables'
