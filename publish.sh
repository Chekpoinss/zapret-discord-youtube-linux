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
if ! gh auth status >/dev/null 2>&1; then gh auth login; fi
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
