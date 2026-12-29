#!/usr/bin/env bash
# Fails if a tracked file looks like it holds a credential, or if a
# local-only secrets file was committed. Run by CI on every push.
set -u
bad=0

for f in .env deploy.env.yaml .streamlit/secrets.toml; do
  if git ls-files --error-unmatch "$f" >/dev/null 2>&1; then
    echo "ERROR: $f is tracked by git (it must stay local and ignored)"; bad=1
  fi
done

PATTERN='gsk_[A-Za-z0-9]{20,}|jina_[A-Za-z0-9]{20,}|lsv2_(pt|sk)_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|GOCSPX-[0-9A-Za-z_-]{10,}|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|"private_key_id"'
hits=$(git grep -InE "$PATTERN" -- . ':!scripts/check_no_secrets.sh' || true)
if [ -n "$hits" ]; then
  echo "ERROR: possible credential in tracked files (values hidden):"
  echo "$hits" | cut -d: -f1,2 | sed 's/$/: <match hidden>/'
  bad=1
fi

[ "$bad" -eq 0 ] && echo "OK: no secret files tracked, no credential patterns found."
exit "$bad"
